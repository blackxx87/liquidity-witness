"use strict";
const sessionButtons = document.querySelectorAll("#accept-replay, #accept-terms, #end-session");
for (const button of sessionButtons) {
  button.addEventListener("click", async () => {
    const accepting = button.id !== "end-session";
    for (const control of sessionButtons) control.disabled = true;
    try {
      const response = await fetch(accepting ? "/api/session/accept" : "/api/session/end", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(accepting ? {version: button.closest("[data-version]").dataset.version} : {})
      });
      if (!response.ok) throw new Error((await response.json()).error);
      const tool = ["#lab", "#inspect", "#watch", "#investigate"].includes(location.hash) ? location.hash : "#investigate";
      const target = accepting ? (button.id === "accept-replay" ? "#alert" : tool) : "";
      history.replaceState(null, "", "/" + target);
      location.reload();
    } catch (error) {
      document.getElementById("session-error").textContent = error.message;
      for (const control of sessionButtons) control.disabled = false;
    }
  });
}
