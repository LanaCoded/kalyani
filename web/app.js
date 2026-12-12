import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Orb } from "react-ai-orb";

// Red "ember" palettes (shaped like the orb's `volcanic` preset); alpha scaled
// per state: idle = faint red glow, listening = hot pulse, thinking = amber.
function ember(a) {
  return {
    mainBgStart: "rgb(60, 12, 6)",
    mainBgEnd: "rgb(160, 26, 8)",
    shadowColor1: `rgba(255, 60, 40, ${0.06 * a})`,
    shadowColor2: `rgba(255, 40, 30, ${0.28 * a})`,
    shadowColor3: `rgba(255, 90, 60, ${0.5 * a})`,
    shadowColor4: `rgba(255, 20, 20, ${0.85 * a})`,
    shapeAStart: "rgb(255, 90, 50)",
    shapeAEnd: "rgba(255, 60, 30, 0)",
    shapeBStart: "rgb(255, 110, 80)",
    shapeBMiddle: "rgb(255, 60, 30)",
    shapeBEnd: "rgba(200, 20, 10, 0)",
    shapeCStart: `rgba(255, 90, 50, ${0.5 * a})`,
    shapeCMiddle: `rgba(255, 120, 70, ${0.6 * a})`,
    shapeCEnd: "rgba(255, 50, 30, 1)",
    shapeDStart: `rgba(60, 12, 6, ${0.5 * a})`,
    shapeDMiddle: `rgba(200, 30, 15, ${0.6 * a})`,
    shapeDEnd: `rgba(255, 60, 30, ${0.7 * a})`,
  };
}
const AMBER = {
  mainBgStart: "rgb(70, 40, 5)", mainBgEnd: "rgb(190, 125, 20)",
  shadowColor1: "rgba(255, 200, 60, 0.05)", shadowColor2: "rgba(255, 180, 40, 0.28)",
  shadowColor3: "rgba(255, 210, 90, 0.5)", shadowColor4: "rgba(255, 170, 30, 0.85)",
  shapeAStart: "rgb(255, 210, 90)", shapeAEnd: "rgba(255, 180, 40, 0)",
  shapeBStart: "rgb(255, 220, 120)", shapeBMiddle: "rgb(255, 180, 40)", shapeBEnd: "rgba(220, 140, 20, 0)",
  shapeCStart: "rgba(255, 210, 90, 0.5)", shapeCMiddle: "rgba(255, 230, 140, 0.6)", shapeCEnd: "rgba(255, 170, 30, 1)",
  shapeDStart: "rgba(70, 40, 5, 0.5)", shapeDMiddle: "rgba(220, 150, 30, 0.6)", shapeDEnd: "rgba(255, 190, 50, 0.7)",
};
const PALETTES = {
  idle: ember(0.35),
  listening: ember(1.0),
  thinking: AMBER,
  executing: ember(0.9),
  speaking: ember(1.0),
};

function App() {
  const [state, setState] = useState("idle");
  const [transcript, setTranscript] = useState("");
  const [result, setResult] = useState("");
  const [backend, setBackend] = useState("auto");

  useEffect(() => {
    const es = new EventSource("/events");
    es.onmessage = (m) => {
      const e = JSON.parse(m.data);
      if (e.type === "state") setState(e.data);
      else if (e.type === "transcript") setTranscript(e.data);
      else if (e.type === "result") setResult(e.data);
    };
    fetch("/backend").then((r) => r.text()).then((t) => setBackend(t.trim()));
    return () => es.close();
  }, []);

  const ptt = (down) => fetch(down ? "/ptt/start" : "/ptt/stop", { method: "POST" });

  return React.createElement(
    React.Fragment, null,
    React.createElement(
      "div",
      {
        id: "orbwrap",
        onPointerDown: () => ptt(true),
        onPointerUp: () => ptt(false),
        onPointerLeave: () => ptt(false),
      },
      React.createElement(Orb, {
        palette: PALETTES[state] || PALETTES.idle,
        size: 3,
        animationSpeedBase: state === "listening" ? 2.4 : 1,
        animationSpeedHue: state === "thinking" ? 2.2 : 1,
      })
    ),
    React.createElement("div", { id: "state" }, state),
    React.createElement("div", { id: "transcript" }, transcript),
    React.createElement("div", { id: "result" }, result),
    React.createElement(
      "div", { id: "bar" },
      ["auto", "groq", "anthropic", "ollama"].map((b) =>
        React.createElement(
          "button",
          {
            key: b,
            className: b === backend ? "on" : "",
            onClick: () => { fetch("/backend", { method: "POST", body: b }); setBackend(b); },
          },
          b
        )
      )
    ),
    React.createElement("div", { id: "hint" }, "hold the orb to talk")
  );
}

createRoot(document.getElementById("root")).render(React.createElement(App));
