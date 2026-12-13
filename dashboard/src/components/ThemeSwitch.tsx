import { useEffect, useState } from "react";
import { currentTheme, setTheme } from "../theme";

/** Header button: switch between the light and dark theme. */
export function ThemeSwitch() {
  const [theme, set] = useState(currentTheme());
  useEffect(() => {
    const on = () => set(currentTheme());
    window.addEventListener("sdlc-theme", on);
    return () => window.removeEventListener("sdlc-theme", on);
  }, []);
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button className="theme-switch" onClick={() => setTheme(next)} aria-label={`Switch to ${next} theme`}
      title={`Switch to ${next} theme`}>
      {theme === "dark" ? "☀️" : "🌙"}
    </button>
  );
}
