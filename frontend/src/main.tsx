import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { isMock, loadConfig } from "./config";
import { CognitoAuth, MockAuth } from "./auth/cognito";
import { createHttpApi } from "./api/client";
import { createMockApi } from "./api/mock";
import { ServicesContext, type Services } from "./services";
import { startPressFx } from "./lib/pressFx";
import "./styles.css";

const root = createRoot(document.getElementById("root")!);

async function start() {
  try {
    const cfg = await loadConfig();
    let services: Services;
    if (isMock) {
      services = { auth: new MockAuth(localStorage), api: createMockApi() };
    } else {
      const auth = new CognitoAuth(cfg.region, cfg.userPoolClientId, localStorage);
      services = { auth, api: createHttpApi(cfg.apiBase, (force) => auth.getIdToken(force)) };
    }
    root.render(
      <StrictMode>
        <ServicesContext.Provider value={services}>
          <App />
        </ServicesContext.Provider>
      </StrictMode>,
    );
  } catch (e) {
    root.render(
      <main className="boot-error">
        <h1>Cutline could not start</h1>
        <p>{e instanceof Error ? e.message : "Please reload the page."}</p>
        <button className="btn btn-primary btn-lg" onClick={() => location.reload()}>Reload</button>
      </main>,
    );
  }
}

startPressFx();
void start();

if ("serviceWorker" in navigator && import.meta.env.PROD) {
  window.addEventListener("load", () => void navigator.serviceWorker.register("/sw.js"));
}
