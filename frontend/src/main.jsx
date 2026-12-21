import React from "react";
import { createRoot } from "react-dom/client";
import "d3-flame-graph/dist/d3-flamegraph.css";
import "./index.css";
import App from "./App.jsx";

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
