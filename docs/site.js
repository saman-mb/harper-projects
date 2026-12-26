const examples = {
  patch: [
    ["Brief approved", "Fix addition in calc.py", "Make add(3, 2) return 5. Only change the arithmetic operator. Leave the tests untouched.", "See the patch"],
    ["Private workspace", "Remy changes one operator", ["− return a - b", "+ return a + b"], "See the review"],
    ["Ready for your review", "Eden checks the patch", "Three tests passed, including the negative number case. The signature and tests are unchanged. Inspect the diff with /harper diff before applying it yourself.", "Start over"]
  ],
  note: [
    ["Brief approved", "Announce offline search", "Write two sentences explaining what changed and why it helps on a train. No performance claims or publishing.", "Read the draft"],
    ["Draft ready", "Remy writes the release note", "You can now search your saved notes offline. On the train, find your meeting details even when the signal drops.", "See the review"],
    ["Ready for your review", "Eden checks the copy", "Two sentences cover offline search and a use case on the train. No speed claims. Review the draft with /harper result before you publish.", "Start over"]
  ]
};

const projects = document.querySelectorAll("[data-project]");
const roles = [...document.querySelectorAll("[data-role]")];
const advance = document.querySelector("#advance");
const demo = document.querySelector("#walkthrough");

function render() {
  const [,project = "patch", role = "harper"] = location.hash.match(/^#(patch|note)\/(harper|remy|eden)$/) || [];
  const index = roles.findIndex(button => button.dataset.role === role);
  const [status, title, detail, action] = examples[project][index];
  projects.forEach(button => button.setAttribute("aria-pressed", button.dataset.project === project));
  roles.forEach(button => button.setAttribute("aria-pressed", button.dataset.role === role));
  demo.style.setProperty("--active", "var(--" + role + ")");
  document.querySelector("#event").textContent = status;
  document.querySelector("#step").textContent = "Step " + (index + 1) + " of 3";
  document.querySelector("#task").textContent = title;
  const body = document.querySelector("#detail");
  if (Array.isArray(detail)) {
    body.replaceChildren(...detail.map(line => {
      const change = document.createElement("code");
      change.textContent = line;
      return change;
    }));
  } else {
    body.textContent = detail;
  }
  advance.querySelector("span").textContent = action;
  advance.onclick = () => location.hash = project + "/" + roles[(index + 1) % roles.length].dataset.role;
  roles.forEach(button => button.onclick = () => location.hash = project + "/" + button.dataset.role);
  if (location.hash.startsWith("#" + project + "/")) demo.scrollIntoView({block: "nearest"});
}
projects.forEach(button => button.onclick = () => location.hash = button.dataset.project + "/harper");
document.querySelectorAll(".scene a").forEach(link => {
  link.addEventListener("click", () => {
    demo.focus({preventScroll: true});
    demo.scrollIntoView();
  });
});
window.addEventListener("hashchange", render);
render();

document.querySelectorAll("[data-copy]").forEach(button => {
  let reset;
  button.onclick = async () => {
    const source = document.getElementById(button.dataset.copy);
    try {
      await navigator.clipboard.writeText(source.textContent);
      button.textContent = "Copied";
    } catch {
      window.getSelection().selectAllChildren(source);
      button.textContent = "Selected";
    }
    clearTimeout(reset);
    reset = setTimeout(() => button.textContent = "Copy", 2000);
  };
});
