import { StrictMode, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { Portfolio } from "./components/Portfolio";
import { Login } from "./components/Login";
import { sessionApi, type AuthState } from "./api";
import { applyTheme } from "./theme";
// fonts are bundled with the dashboard (SIL Open Font License), so nothing is fetched from a font CDN
import "@fontsource-variable/source-sans-3/wght.css";
import "@fontsource/source-code-pro/400.css";
import "@fontsource/source-code-pro/500.css";
import "./styles.css";
import "./workspace.css";

applyTheme(); // before the first paint, so the page does not flash in the other theme

/** The same UI serves one project (`sdlc dashboard`) or many (`sdlc portfolio --serve`). */
function Root() {
  const [mode, setMode] = useState<string | null>(null);
  const [auth, setAuth] = useState<AuthState | null>(null);
  const check = useCallback(() => {
    sessionApi.status().then(setAuth, () => setAuth({ user: null, setup_needed: false }));
  }, []);
  useEffect(() => {
    fetch("/api/mode").then((r) => r.json()).then((d) => setMode(d.mode), () => setMode("project"));
  }, []);
  useEffect(() => {
    if (mode !== "project") return;
    check();
    window.addEventListener("sdlc-signed-out", check);
    return () => window.removeEventListener("sdlc-signed-out", check);
  }, [mode, check]);
  if (mode === null) return null;
  if (mode === "portfolio") return <Portfolio />;
  if (auth === null) return null;
  if (!auth.user) return <Login setup={auth.setup_needed} onSignedIn={(user) => setAuth({ user, setup_needed: false })} />;
  return <App user={auth.user} onSignOut={() => sessionApi.logout().finally(check)} />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Root />
  </StrictMode>,
);
