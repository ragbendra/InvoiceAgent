// Wires the sign-in design to the session endpoints.
const $ = (selector) => document.querySelector(selector);
const buttons = [$("#enter-demo-btn"), $("#signin-submit-btn")];
const WAKE_HINT_MS = 4000;

function busy(active) {
  buttons.forEach((button) => (button.disabled = active));
  $("#signin-spinner").hidden = !active;
  $("#signin-btn-label").textContent = active ? "Signing in" : "Sign in";
}

function landStamp() {
  const stamp = $("#success-stamp");
  stamp.hidden = false;
  stamp.classList.remove("hidden", "opacity-0");
  stamp.animate([{ opacity: 0, scale: 2 }, { opacity: 1, scale: 1 }], { duration: 400, easing: "cubic-bezier(.3,1.5,.5,1)" });
}

async function enter(url, body) {
  const note = $("#wrong-password-note");
  note.hidden = true;
  busy(true);
  const slow = setTimeout(() => ($("#waking-up-banner").hidden = false), WAKE_HINT_MS);
  try {
    const response = await fetch(url, {
      method: "POST",
      headers: body && { "Content-Type": "application/json" },
      body: body && JSON.stringify(body),
    });
    if (!response.ok) throw new Error(response.status === 401 ? "Incorrect username or password." : "Sign-in failed. Try again.");
    landStamp();
    setTimeout(() => location.assign("/"), 800);
  } catch (error) {
    note.lastElementChild.textContent = error.message;
    note.hidden = false;
    busy(false);
  } finally {
    clearTimeout(slow);
    $("#waking-up-banner").hidden = true;
  }
}

$("#enter-demo-btn").onclick = () => enter("/auth/demo");
$("#signin-form").onsubmit = (event) => {
  event.preventDefault();
  enter("/auth/login", { username: $("#username-input").value.trim(), password: $("#password-input").value });
};
fetch("/health").then(
  (response) => response.ok,
  () => false,
).then((up) => {
  if (up) return;
  $("#service-status-label").textContent = "Service unreachable";
  $("#service-status-dot").style.background = "#D7263D";
});
