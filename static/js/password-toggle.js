document.querySelectorAll(".ica-password-toggle").forEach((button) => {
  const input = document.getElementById(button.getAttribute("aria-controls"));
  if (!input || input.type !== "password") return;

  function setVisible(visible) {
    input.type = visible ? "text" : "password";
    const label = visible ? button.dataset.hide : button.dataset.show;
    button.setAttribute("aria-label", label);
    button.title = label;
  }

  setVisible(false);
  button.hidden = false;
  button.addEventListener("click", () => setVisible(input.type === "password"));
  input.form.addEventListener("submit", () => setVisible(false));
  window.addEventListener("pagehide", () => setVisible(false));
});
