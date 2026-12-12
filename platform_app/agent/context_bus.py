"""Shared, evidence-labelled inputs to event, chat and stock research."""
from time import perf_counter
from ..finance import frameworks, user_rag, review_rag


class AgentContextAssembler:
    def __init__(self, store):
        self.store = store
        self.tools = []

    def run(self, fn, *args, **kwargs):
        start = perf_counter()
        try:
            return fn(*args, **kwargs)
        finally:
            self.tools.append({"name": fn.__name__, "seconds": round(perf_counter()-start, 3)})

    def assemble(self, query, skills=(), symbol="", books=True, documents=(), evidence=None, related_symbols=()):
        frames = frameworks.selected(skills)
        sources = self.run(user_rag.retrieve_knowledge, self.store, query, symbol, books=books)
        with self.store.db() as db:
            for doc in reversed(list(dict.fromkeys(documents))[:8]):
                row = db.execute("""SELECT c.id,c.excerpt,c.location,d.filename FROM user_knowledge_chunks c
                  JOIN user_knowledge_docs d ON d.id=c.doc_id WHERE d.id=? AND d.enabled
                  ORDER BY instr(c.excerpt,?) DESC,c.id LIMIT 1""", (doc,query)).fetchone()
                if row:
                    url=f"/api/v1/knowledge/chunks/{row['id']}"
                    sources=[s for s in sources if s.get("url")!=url]
                    sources.insert(0,dict(ref="K",url=url,source=row["filename"]+" · "+row["location"],excerpt=row["excerpt"]))
        i=0
        for source in sources:
            if source["ref"].startswith("K"):
                i+=1
                source["ref"]=f"K{i}"
        sources.extend(self.run(review_rag.recall,self.store,query,[s for s in [symbol,*related_symbols] if s]))
        facts={**(evidence or {}), **{s["ref"]:s for s in sources}}
        checks=self.run(frameworks.checks,frames,facts)
        return dict(sources=sources,checks=checks,protocols=[f["protocol"] for f in frames],tools=self.tools)
