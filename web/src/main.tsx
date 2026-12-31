import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./styles.css";

document.documentElement.dataset.colors = localStorage.getItem("colors") ?? "bright";
const root = document.getElementById("root");

if (root)
  createRoot(root).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
