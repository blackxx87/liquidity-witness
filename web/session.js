"use strict";
const sessionAction = document.querySelector("#accept-terms, #end-session");
sessionAction?.addEventListener("click", async () => {
  const accepting = sessionAction.id === "accept-terms";
  sessionAction.disabled = true;
  try {
    const response = await fetch(accepting ? "/api/session/accept" : "/api/session/end", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(accepting ? {version: sessionAction.dataset.version} : {})
    });
    if (!response.ok) throw new Error((await response.json()).error);
    location.replace("/");
  } catch (error) {
    document.getElementById("session-error").textContent = error.message;
    sessionAction.disabled = false;
  }
});
