import { useState } from "react";

export default function App() {
  const [reply, setReply] = useState("");

  async function ping() {
    if (!window.jade || !window.jade.invoke) {
      setReply("jade bridge 不可用（请在 JadeUI 窗口中运行）");
      return;
    }
    try {
      const result = await window.jade.invoke("ping", "hello from react");
      setReply(String(result ?? "ok"));
    } catch (err) {
      setReply(String(err));
    }
  }

  return (
    <main
      style={{
        fontFamily: '"Segoe UI", system-ui, sans-serif',
        minHeight: "100vh",
        display: "grid",
        placeContent: "center",
        gap: 12,
        textAlign: "center",
      }}
    >
      <h1>{{TITLE}}</h1>
      <p>React + Vite + JadeUI</p>
      <button onClick={ping}>调用 Python IPC</button>
      {reply ? <p style={{ opacity: 0.75 }}>{reply}</p> : null}
    </main>
  );
}
