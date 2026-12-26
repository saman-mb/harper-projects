const steps = [
  ["Brief approved", "Fix addition in calc.py", "Make 3 + 2 return 5. Keep the function signature and the existing tests unchanged.", "See the patch →"],
  ["Private copy", "Remy changed one line", ["− return left - right", "+ return left + right"], "Check the evidence →"],
  ["Ready for owner review", "Eden checked the patch", "Three sample tests passed. The signature and tests stayed the same. The original file is untouched.", "Start again ↺"]
];
const roles = [...document.querySelectorAll("[data-role]")];
const next = document.getElementById("advance");
let position = 0;
function show(index) {
  position = index;
  const [event, title, detail, action] = steps[index];
  roles.forEach((button, i) => button.setAttribute("aria-pressed", String(i === index)));
  document.getElementById("event").textContent = event;
  document.getElementById("task").textContent = title;
  document.getElementById("step").textContent = (index + 1) + " of 3";
  const content = document.getElementById("detail");
  if (Array.isArray(detail)) {
    content.replaceChildren(...detail.map(line => {
      const code = document.createElement("code");
      code.className = "change";
      code.textContent = line;
      return code;
    }));
  } else {
    content.textContent = detail;
  }
  next.textContent = action;
}
next.addEventListener("click", () => show((position + 1) % steps.length));
roles.forEach((button, index) => button.addEventListener("click", () => show(index)));
document.querySelectorAll("[data-copy]").forEach(button => {
  button.addEventListener("click", async () => {
    const el = document.getElementById(button.dataset.copy);
    try {
      await navigator.clipboard.writeText(el.textContent);
      button.textContent = "Copied";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(el);
      window.getSelection().removeAllRanges();
      window.getSelection().addRange(range);
      button.textContent = "Selected";
    }
    setTimeout(() => { button.textContent = "Copy"; }, 2000);
  });
});
