const element = (id) => document.getElementById(id);
const form = element("run-form");
const exercise = element("exercise");
const strategy = element("strategy");
const mode = element("mode");
const runButton = element("run");
const details = element("details");
const status = element("status");
const metrics = element("metrics");
const tasks = new Map();
const labels = { cart: "Cart totals", labels: "Label normalization", quantity: "Inventory limits" };

function node(tag, text, cssClass) {
  const child = document.createElement(tag);
  if (text !== undefined) child.textContent = text;
  if (cssClass) child.className = cssClass;
  return child;
}

function setStatus(message, state) {
  status.textContent = message;
  status.dataset.state = state;
}

function showResult(result) {
  const { attempts, retrieved_documents: sources } = result;
  setStatus(result.error || (result.accepted ? "Patch accepted" : "Stopped without acceptance"),
    result.accepted ? "success" : "error");
  metrics.replaceChildren();
  for (const [value, title] of [[attempts.length, "Attempts"], [sources.length, "Sources"], [result.tool_calls.length, "MCP calls"]]) {
    const metric = node("div", undefined, "metric");
    metric.append(node("strong", value), node("span", title));
    metrics.append(metric);
  }
  metrics.hidden = false;
  element("plan-panel").hidden = !result.plan;
  element("plan").textContent = result.plan;
  const sourcesPanel = element("sources");
  sourcesPanel.replaceChildren();
  for (const source of sources) {
    const card = node("article", undefined, "source");
    const location = source.page ? `Page ${source.page} · ` : "";
    card.append(
      node("h3", source.path),
      node("small", `${location}Passage ${source.passage} · Similarity ${source.score.toFixed(2)}`),
      node("p", source.text),
    );
    sourcesPanel.append(card);
  }
  if (!sources.length) sourcesPanel.append(node("p", "No matching documents were retrieved."));
  element("tools").replaceChildren(...result.tool_calls.map((tool) => node("li", tool)));
  const attemptsPanel = element("attempts");
  attemptsPanel.replaceChildren();
  attempts.forEach((attempt, index) => {
    const card = node("details", undefined, "attempt");
    card.open = index === attempts.length - 1;
    const verdict = result.strategy === "multi" ? ` · Reviewer: ${attempt.verdict}` : "";
    card.append(node("summary", `Attempt ${index + 1} · ${attempt.test.passed ? "Tests passed" : "Tests failed"}${verdict}`));
    if (result.strategy === "multi") card.append(node("p", attempt.feedback));
    card.append(node("pre", attempt.test.output, "terminal"));
    attemptsPanel.append(card);
  });
  if (!attempts.length) attemptsPanel.append(node("p", "The run ended before verification."));
  const diff = attempts.at(-1)?.test.diff;
  element("patch-panel").hidden = !diff;
  const patch = element("patch");
  patch.replaceChildren();
  for (const line of (diff || "").trimEnd().split("\n")) {
    const style = line.startsWith("+") ? "addition" : line.startsWith("-") ? "deletion" : line.startsWith("@@") ? "hunk" : "";
    patch.append(node("span", line + "\n", style));
  }
  details.hidden = false;
}

async function run() {
  const fields = [runButton, exercise, strategy, mode];
  fields.forEach((field) => { field.disabled = true; });
  metrics.hidden = true;
  details.hidden = true;
  runButton.firstChild.textContent = "Running… ";
  setStatus("Running assistant", "busy");
  try {
    const response = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ exercise: exercise.value, strategy: strategy.value, mode: mode.value }),
    });
    if (!response.headers.get("content-type")?.includes("application/json")) {
      throw new Error("The server could not complete the run.");
    }
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    showResult(result);
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    fields.forEach((field) => { field.disabled = false; });
    runButton.firstChild.textContent = "Run assistant ";
  }
}

form.addEventListener("submit", (event) => { event.preventDefault(); run(); });
exercise.addEventListener("change", () => { element("task").textContent = tasks.get(exercise.value); });
mode.addEventListener("change", () => {
  element("mode-note").textContent = mode.value === "live" ? "OpenAI model · Docker verification" : "Offline demo · scripted model replies";
});

async function initialize() {
  try {
    const response = await fetch("/api/config");
    if (!response.ok) throw new Error("Could not load exercises.");
    const config = await response.json();
    for (const entry of config.exercises) {
      tasks.set(entry.name, entry.task);
      const option = node("option", labels[entry.name] || entry.name);
      option.value = entry.name;
      exercise.append(option);
    }
    element("mode-control").hidden = !config.live_available;
    element("task").textContent = tasks.get(exercise.value);
    await run();
  } catch (error) {
    setStatus(error.message, "error");
  }
}

initialize();
