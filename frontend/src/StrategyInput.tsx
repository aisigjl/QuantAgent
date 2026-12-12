import { useEffect, useRef, useState } from "react";
import { HoverTip } from "./HoverTip";
import { api, Item } from "./api";

interface Dictation {
  lang: string;
  onresult: ((e: { results: { transcript: string }[][] }) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  abort(): void;
}
type BrowserSpeech = Window & {
  SpeechRecognition?: new () => Dictation;
  webkitSpeechRecognition?: new () => Dictation;
};

export function StrategyInput({
  onConfirm,
}: {
  onConfirm: (spec: Item) => void;
}) {
  const [text, setText] = useState("按20日动量排名选前2只，每5个交易日调仓");
  const [parsed, setParsed] = useState<Item>(),
    [message, setMessage] = useState(""),
    [listening, setListening] = useState(false);
  const recorder = useRef<Dictation | null>(null);
  useEffect(
    () => () => {
      recorder.current?.abort();
    },
    [],
  );
  const browser = window as BrowserSpeech;
  const Speech = browser.SpeechRecognition || browser.webkitSpeechRecognition;
  function edit(value: string) {
    setText(value);
    setParsed(undefined);
    setMessage("");
  }
  function dictate() {
    if (!Speech) return;
    const engine = new Speech();
    engine.lang = "zh-CN";
    recorder.current = engine;
    engine.onresult = (e) => edit(e.results[0][0].transcript);
    engine.onend = () => setListening(false);
    engine.onerror = (e) => {
      setListening(false);
      setMessage("语音转写未完成（" + e.error + "），可以输入策略描述。");
    };
    try {
      engine.start();
      setListening(true);
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "处理失败，请重试");
    }
  }
  async function parse() {
    try {
      const rule = await api("/finance/quant/parse", { description: text });
      setParsed(rule);
      onConfirm({ ...rule, user_raw_prompt: text });
      setMessage("");
    } catch (e) {
      setParsed(undefined);
      setMessage(e instanceof Error ? e.message : "处理失败，请重试");
    }
  }
  return (
    <section className="command">
      <h2>用文字或语音配置回测</h2>
      <label>
        策略描述
        <input value={text} onChange={(e) => edit(e.target.value)} />
      </label>
      <div className="toolbar">
        {[
          "按10日动量排名选前2只，每5个交易日调仓",
          "按20日动量排名选前3只，每10个交易日调仓",
        ].map((example) => (
          <button key={example} onClick={() => edit(example)}>
            {example}
          </button>
        ))}
      </div>
      <div className="toolbar">
        {
          <HoverTip as="button"
            disabled={listening || !Speech}
            tip={!Speech ? "当前浏览器不支持语音输入" : undefined}
            onClick={dictate}
          >
            {listening ? "正在听写…" : "语音输入"}
          </HoverTip>
        }
        <button onClick={parse}>解析规则</button>
      </div>
      {parsed && (
        <div>
          <p>{parsed.description}</p>
        </div>
      )}
      {message && <p role="status">{message}</p>}
    </section>
  );
}
