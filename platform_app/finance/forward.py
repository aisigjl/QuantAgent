"""Atomic, append-only paper books with independent Agent/user branches."""
import copy
import json
from datetime import datetime, date
from decimal import ROUND_HALF_UP
from zoneinfo import ZoneInfo
from fastapi import APIRouter
from pydantic import Field
from .rules import StrictModel, Account, Proposal, evaluate, fees, instrument, D, money
from .quality import reference_snapshot, market_date, fingerprint
from .evidence import validate_bars
from ..store import now

SH=ZoneInfo('Asia/Shanghai')

def clock(): return datetime.now(SH)

class Book(StrictModel):
    name: str = Field(min_length=1,max_length=200)
    account_id: str
    mode: str = Field(default='forward',pattern='^(forward|replay)$')
    initial_date: date | None = None
    slippage: float = Field(default=.001,ge=0,le=.02)

class Order(StrictModel):
    branch: str = Field(pattern='^(agent|user)$')
    proposal: Proposal
    decision_id: str | None = None
    alternative: int | None = Field(default=None,ge=0)
    note: str = Field(default='',max_length=2000)
    request_key: str = Field(min_length=1,max_length=100)

class Advance(StrictModel):
    market_date: date
    history_ids: list[str] = Field(min_length=1,max_length=100)
    request_key: str = Field(min_length=1,max_length=100)


def mutate(store,book_id,operation):
    # The account state and every associated ledger entry commit together.
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute("SELECT body FROM objects WHERE kind='forward_books' AND id=? ORDER BY version DESC LIMIT 1",(book_id,)).fetchone()
        if not row: raise KeyError('前向账户不存在')
        old=json.loads(row[0]);value=copy.deepcopy(old)
        changed=operation(value)
        if not changed: return old
        value.update(version=old['version']+1,updated_at=now())
        db.execute('INSERT INTO objects VALUES (?,?,?,?)',('forward_books',book_id,value['version'],json.dumps(value,ensure_ascii=False)))
        return value


def reconcile(book):
    checks=[]
    for branch,account in book['branches'].items():
        cash=D(book['initial_account']['cash']);quantities={p['ticker']:p['quantity'] for p in book['initial_account']['positions']}
        for entry in book['ledger']:
            if entry['branch']!=branch: continue
            cash+=D(entry.get('cash_delta',0))
            ticker=entry.get('ticker')
            if ticker: quantities[ticker]=quantities.get(ticker,0)+entry.get('quantity_delta',0)
        actual={p['ticker']:p['quantity'] for p in account['positions']}
        matches=money(cash)==money(account['cash']) and all(quantities.get(t,0)==actual.get(t,0) for t in quantities.keys()|actual.keys())
        checks.append({'branch':branch,'balanced':matches,'expected_cash':money(cash),'actual_cash':account['cash'],'expected_quantities':quantities,'actual_quantities':actual})
    elapsed=max(0,(clock()-datetime.fromisoformat(book['created_at'])).total_seconds())
    return {'checks':checks,'balanced':all(x['balanced'] for x in checks),'observed_calendar_days':int(elapsed//86400) if book['mode']=='forward' else 0,
        'observed_sessions':len(book['settlements']) if book['mode']=='forward' else 0,'mode':book['mode'],
        'observation_note':'真实经过时间，不包含历史回放；满月观察仍需实际等待。' if book['mode']=='forward' else '历史回放，不计入真实前向观察。'}


def create_book(store,body):
    stored=store.get('accounts',body.account_id);account=Account.model_validate(stored['account']).model_dump()
    refs=reference_snapshot(store);cal=refs['calendar']
    initial=body.initial_date.isoformat() if body.initial_date else market_date(cal,clock())
    if not cal or initial not in cal['sessions']: raise ValueError('初始日期需要在冻结交易日历中')
    if body.mode=='forward' and initial!=market_date(cal,clock()): raise ValueError('真实前向账户必须从当前最近已完成交易日开始，不能回填历史')
    for p in account['positions']: instrument(p['ticker'],p['name'])
    return store.save('forward_books',{'name':body.name,'mode':body.mode,'account_id':body.account_id,'account_version':stored['version'],
        'initial_account':account,'branches':{'agent':copy.deepcopy(account),'user':copy.deepcopy(account)},'reference_data':refs,
        'slippage':body.slippage,'initial_date':initial,'last_date':initial,'created_at':now(),'orders':[],'ledger':[],
        'receivables':[],'settlements':[],'requests':{},'prices':{},'equity':[],
        'limitations':['模拟成交不保证真实成交；次日或更晚开盘执行，T+1、涨跌停、费用和滑点限制适用。','公司行动仅覆盖冻结记录；股份按生效日到账，未适配差异红利税与零碎股。']})


def submit(store,book_id,body):
    decision=store.get('decisions',body.decision_id) if body.decision_id else None
    if body.branch=='agent' and not decision: raise ValueError('Agent 分支需要来源方案，不能伪造研究员建议')
    if decision:
        if decision.get('demo'): raise ValueError('演示方案不能写入真实或回放研究账户')
        if body.alternative is None or body.alternative>=len(decision['proposals']): raise ValueError('请选择来源方案中的备选项')
        source=decision['proposals'][body.alternative]
        if source['proposal']!=body.proposal.model_dump(): raise ValueError('提交方案与来源建议不一致')
    def operation(book):
        key='order:'+body.request_key
        digest=fingerprint(body.model_dump(mode='json'))
        if key in book['requests']:
            if book['requests'][key]!=digest: raise ValueError('同一请求标识对应不同订单，请刷新后重新提交')
            return False
        if len(book['orders'])>=5000: raise ValueError('单个前向账户最多5000笔订单，请新建观察期')
        proposal=body.proposal.model_dump();instrument(proposal['ticker'])
        if decision and Account.model_validate(decision['account_snapshot']).model_dump()!=book['branches'][body.branch]:
            raise ValueError('来源建议账户不匹配当前模拟分支，请以当前分支账户生成建议')
        if decision and source.get('market_date')!=book['last_date']: raise ValueError('来源建议日期与当前账本日期不同')
        order={'id':body.request_key,**body.model_dump(),'proposal':proposal,'signal_date':book['last_date'],'submitted_at':now(),
            'status':'pending','earliest_after':max(book['last_date'],clock().date().isoformat()) if book['mode']=='forward' else book['last_date']}
        if proposal['action']=='hold': order.update(status='hold',reason='维持现状，不产生模拟成交')
        book['orders'].append(order);book['requests'][key]=digest
        book['ledger'].append({'kind':'order','branch':body.branch,'order_id':order['id'],'date':book['last_date'],'recorded_at':now(),'cash_delta':0,'quantity_delta':0,'ticker':proposal['ticker'],'status':order['status']})
        return True
    return mutate(store,book_id,operation)


def advance(store,book_id,body):
    day=body.market_date.isoformat();histories={}
    for key in body.history_ids:
        item=store.get('evidence',key)
        if item['kind']!='history' or item['quality']!='verified': raise ValueError('结算需要校验通过的真实日线证据')
        bars=validate_bars(item['normalized']['bars']);ticker=item['normalized']['ticker']
        if ticker in histories: raise ValueError('同一标的不能提供多个可能冲突的历史来源')
        histories[ticker]=(item,bars)
    def operation(book):
        key='settle:'+body.request_key
        digest=fingerprint(body.model_dump(mode='json'))
        if key in book['requests']:
            if book['requests'][key]!=digest: raise ValueError('同一结算请求标识对应不同数据，不能重写已结算日期')
            return False
        if day<=book['last_date']: raise ValueError('结算日期必须前进；已结算日期不能重写')
        cal=book['reference_data']['calendar']
        sessions=[s for s in cal['sessions'] if s>book['last_date']]
        if not sessions or day!=sessions[0]: raise ValueError('必须逐个交易日结算，不能跳过未记录日期；日历不足需更新未来参考数据')
        if book['mode']=='forward':
            if day>market_date(cal,clock()) or day<datetime.fromisoformat(book['created_at']).astimezone(SH).date().isoformat():
                raise ValueError('前向结算只能使用创建后真实经过且已经收盘的交易日')
        required={p['ticker'] for a in book['branches'].values() for p in a['positions'] if p['quantity']}
        required.update(o['proposal']['ticker'] for o in book['orders'] if o['status']=='pending' and o['earliest_after']<day)
        market={}
        for ticker in required:
            if ticker not in histories: raise ValueError(ticker+' 缺少日线证据，无法核对整个账户')
            item,bars=histories[ticker];index=next((i for i,b in enumerate(bars) if b['date']==day),None)
            if index is None or index==0: raise ValueError(ticker+' 缺少结算日或前一条日线')
            if bars[index-1]['date']!=book['last_date']: raise ValueError('前一日行情与账本交易日不一致；停牌缺口需核对后提供明确记录')
            market[ticker]={'bar':bars[index],'prior':bars[index-1]['close'],'evidence_id':item['id'],'evidence_version':item['version']}
        actions=[a for a in book['reference_data']['corporate_actions'] if a['effective_date']==day]
        for branch,account in book['branches'].items():
            positions={p['ticker']:p for p in account['positions']}
            for p in positions.values(): p['sellable']=p['quantity']
            for a in actions:
                p=positions.get(a['ticker'])
                if not p or not p['quantity']: continue
                if a['kind']=='delisting': raise ValueError('未适配退市清算，停止推进账户')
                if a['kind']!='distribution': continue
                old=p['quantity'];new=D(old)*D(a['share_multiplier'])
                if new!=new.to_integral_value(): raise ValueError('公司行动涉及零碎股，不能虚构结算')
                p['quantity']=p['sellable']=int(new);p['cost']=max(0,float((D(p['cost'])-D(a['cash_per_share']))/D(a['share_multiplier'])))
                amount=money(D(old)*D(a['cash_per_share']))
                if amount: book['receivables'].append({'branch':branch,'ticker':a['ticker'],'amount':amount,'pay_date':a['pay_date'],'action_id':a['id']})
                book['ledger'].append({'kind':'corporate_action','branch':branch,'ticker':a['ticker'],'date':day,'quantity_delta':int(new)-old,'cash_delta':0,'dividend_receivable':amount,'source':a})
            unpaid=[]
            for receivable in book['receivables']:
                if receivable['branch']==branch and receivable['pay_date']<=day:
                    account['cash']=money(D(account['cash'])+D(receivable['amount']))
                    book['ledger'].append({'kind':'dividend_payment','branch':branch,'ticker':receivable['ticker'],'date':day,'cash_delta':receivable['amount'],'quantity_delta':0,'action_id':receivable['action_id']})
                else: unpaid.append(receivable)
            book['receivables']=unpaid
            quotes={}
            for ticker,m in market.items():
                prior=D(m['prior']);rule=instrument(ticker)
                for a in actions:
                    if a['ticker']==ticker and a['kind']=='distribution': prior=(prior-D(a['cash_per_share']))/D(a['share_multiplier'])
                cap=D(rule['limit_pct'])/100
                quotes[ticker]={'ticker':ticker,'price':m['bar']['open'],'prev_close':float(prior),'limit_up':float((prior*(1+cap)).quantize(D(rule['tick']),rounding=ROUND_HALF_UP)),
                    'limit_down':float((prior*(1-cap)).quantize(D(rule['tick']),rounding=ROUND_HALF_UP)),'volume':m['bar']['volume'],'quality':'verified','market_date':day,'evidence_id':m['evidence_id']}
            for order in book['orders']:
                if order['branch']!=branch or order['status']!='pending' or order['earliest_after']>=day: continue
                proposal=order['proposal'];ticker=proposal['ticker'];rule=instrument(ticker);m=market[ticker]
                fill=(D(m['bar']['open'])*(1+D(book['slippage']) if proposal['action']=='buy' else 1-D(book['slippage']))).quantize(D(rule['tick']),rounding=ROUND_HALF_UP)
                q={**quotes[ticker],'price':float(fill)}
                account['positions']=list(positions.values())
                decision=evaluate(account,proposal,{**quotes,ticker:q},day)
                if not D(m['bar']['low'])<=fill<=D(m['bar']['high']): decision.update(status='no_trade',quantity=0,reasons=['滑点后成交价超出当日价格区间'])
                entry={'branch':branch,'date':day,'ticker':ticker,'order_id':order['id'],'evidence_id':m['evidence_id'],'decision':decision,'cash_delta':0,'quantity_delta':0}
                if decision['status']=='eligible':
                    qty=decision['quantity'];charge=fees(fill*qty,proposal['action'],rule,account['policy'])
                    p=positions.setdefault(ticker,{'ticker':ticker,'quantity':0,'sellable':0,'cost':0,'name':'','sector':'未分类'})
                    delta=qty if proposal['action']=='buy' else -qty
                    cash_delta=-(fill*qty+charge) if delta>0 else fill*qty-charge
                    if delta>0: p['cost']=float((D(p['cost'])*p['quantity']+fill*qty+charge)/(p['quantity']+qty))
                    else: p['sellable']-=qty
                    p['quantity']+=delta;account['cash']=money(D(account['cash'])+cash_delta)
                    entry.update(kind='fill',quantity_delta=delta,cash_delta=money(cash_delta),fees=money(charge),price=float(fill))
                    order.update(status='filled',filled_quantity=qty,fill_date=day)
                else:
                    entry.update(kind='rejection',reasons=decision['reasons']);order.update(status='rejected',reason='；'.join(decision['reasons']),fill_date=day)
                book['ledger'].append(entry)
            account['positions']=list(positions.values())
            pending=sum(D(x['amount']) for x in book['receivables'] if x['branch']==branch)
            invested=sum(D(p['quantity'])*D(market[p['ticker']]['bar']['close']) for p in positions.values() if p['quantity'])
            book['equity'].append({'date':day,'branch':branch,'cash':account['cash'],'invested':money(invested),'receivable':money(pending),'equity':money(D(account['cash'])+invested+pending)})
        book['last_date']=day;book['requests'][key]=digest
        book['settlements'].append({'date':day,'recorded_at':now(),'evidence':[{'id':x[0]['id'],'version':x[0]['version']} for x in histories.values()]})
        if not reconcile(book)['balanced']: raise ValueError('账本对账失败，整个结算回滚')
        return True
    return mutate(store,book_id,operation)


def router(store):
    api=APIRouter(prefix='/api/v1/finance/forward')
    @api.get('')
    def books(): return [{**b,'reconciliation':reconcile(b)} for b in store.list('forward_books')]
    @api.post('')
    def create(body:Book): return create_book(store,body)
    @api.get('/{book_id}')
    def detail(book_id:str):
        b=store.get('forward_books',book_id);return {**b,'reconciliation':reconcile(b)}
    @api.post('/{book_id}/orders')
    def order(book_id:str,body:Order): return submit(store,book_id,body)
    @api.post('/{book_id}/advance')
    def settle(book_id:str,body:Advance): return advance(store,book_id,body)
    @api.post('/{book_id}/account-snapshot')
    def account_snapshot(book_id:str,body:dict):
        book=store.get('forward_books',book_id);branch=body.get('branch')
        if branch not in ('agent','user'): raise ValueError('请选择账户分支')
        return store.save('accounts',{'account':book['branches'][branch],'forward_book_id':book_id,'forward_version':book['version'],'branch':branch})
    @api.post('/{book_id}/references')
    def references(book_id:str):
        refs=reference_snapshot(store)
        def operation(book):
            old=book['reference_data'];day=book['last_date'];cal=refs['calendar']
            if not cal or [d for d in cal['sessions'] if book['initial_date']<=d<=day]!=[d for d in old['calendar']['sessions'] if book['initial_date']<=d<=day]:
                raise ValueError('新日历改变了已结算区间，不能覆盖历史账本')
            def past(items): return {a['id']:a['content_hash'] for a in items if book['initial_date']<a['effective_date']<=day}
            if past(refs['corporate_actions'])!=past(old['corporate_actions']): raise ValueError('已结算公司行动有更正，需要单独核对，不能覆盖历史现金和股数')
            book.setdefault('reference_versions',[]).append({'at':now(),'as_of':day,'reference_data':old})
            book['reference_data']=refs
            return True
        return mutate(store,book_id,operation)
    @api.get('/{book_id}/export')
    def export(book_id:str):
        from fastapi.responses import Response
        import csv,io
        book=store.get('forward_books',book_id);out=io.StringIO();fields=['date','branch','kind','ticker','order_id','cash_delta','quantity_delta','fees','price']
        writer=csv.DictWriter(out,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(book['ledger'])
        return Response('\ufeff'+out.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="forward-ledger.csv"'})
    return api
