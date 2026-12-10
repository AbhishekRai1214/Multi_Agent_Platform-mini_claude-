const element = (id) => document.getElementById(id);
const form = element("run-form");
const exercise = element("exercise");
const strategy = element("strategy");
const mode = element("mode");
const runButton = element("run");
const details = element("details");
const status = element("status");
const metrics = element("metrics");
const traceSelect = element("trace-select");
const replayButton = element("replay");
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

function showResult(result, trace = null) {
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
  const metadata = element("trace-meta");
  const commit = trace?.subject.base_commit;
  const parts = [];
  if (trace) parts.push("Replay from saved evidence");
  if (commit) parts.push(`Base ${commit.slice(0, 12)}`);
  const heldOut = trace?.subject.hidden_passed;
  if (typeof heldOut === "boolean") parts.push(heldOut ? "Held-out tests passed" : "Held-out tests failed");
  if (result.prompt_tokens || result.completion_tokens) {
    parts.push(`${result.prompt_tokens} input / ${result.completion_tokens} output tokens`);
  }
  metadata.textContent = parts.join(" · ");
  metadata.hidden = !parts.length;
  element("plan-panel").hidden = !result.plan;
  element("plan").textContent = result.plan;
  const sourcesPanel = element("sources");
  sourcesPanel.replaceChildren();
  for (const source of sources) {
    const card = node("article", undefined, "source");
    const location = source.page ? `Page ${source.page} · ` :
      source.start_line ? `Lines ${source.start_line}–${source.end_line} · ` : "";
    const heading = node("h3", source.path);
    const repository = trace?.subject.repository;
    if (repository && /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repository) &&
        /^[a-f0-9]{40}$/.test(source.commit) && source.start_line) {
      const link = node("a", source.path);
      const path = source.path.split("/").map(encodeURIComponent).join("/");
      link.href = `https://github.com/${repository}/blob/${source.commit}/${path}#L${source.start_line}-L${source.end_line}`;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      heading.replaceChildren(link);
    }
    card.append(
      heading,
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
    if (attempt.test.diff && index !== attempts.length - 1) {
      const previousPatch = node("details");
      previousPatch.append(node("summary", "View this attempt’s patch"), node("pre", attempt.test.diff, "terminal"));
      card.append(previousPatch);
    }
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
  const events = result.events || [];
  element("trace-panel").hidden = !events.length;
  element("events").replaceChildren(...events.map((event) => {
    const item = node("li");
    const step = node("details");
    const label = event.type === "mcp" ? `MCP · ${event.tool}` :
      event.type === "model" ? `Model · ${event.role}` :
      event.type === "held_out" ? "Held-out tests" : `Verification · attempt ${event.attempt}`;
    step.append(node("summary", label), node("pre", JSON.stringify(event, null, 2), "terminal"));
    item.append(step);
    return item;
  }));
  details.hidden = false;
}

async function run() {
  const fields = [runButton, exercise, strategy, mode, replayButton];
  fields.forEach((field) => { field.disabled = true; });
  metrics.hidden = true;
  element("trace-meta").hidden = true;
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
    await refreshTraces(result.trace_id);
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    fields.forEach((field) => { field.disabled = false; });
    runButton.firstChild.textContent = "Run assistant ";
    replayButton.disabled = !traceSelect.value;
  }
}

async function refreshTraces(selected) {
  try {
    const response = await fetch("/api/traces");
    if (!response.ok) return;
    const records = await response.json();
    traceSelect.replaceChildren();
    for (const record of records) {
      const date = new Date(record.created_at).toLocaleString();
      const label = labels[record.name] || record.name;
      const option = node("option", `${label} · ${record.strategy} · ${date}`);
      option.value = record.id;
      traceSelect.append(option);
    }
    if (selected) traceSelect.value = selected;
    traceSelect.disabled = !records.length;
    replayButton.disabled = !traceSelect.value;
  } catch {
    // The live result stays available when saved run history cannot be loaded.
  }
}

replayButton.addEventListener("click", async () => {
  replayButton.disabled = true;
  runButton.disabled = true;
  try {
    const response = await fetch(`/api/traces/${encodeURIComponent(traceSelect.value)}`);
    if (!response.ok) throw new Error("Could not load the saved run.");
    const trace = await response.json();
    showResult(trace.run, trace);
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    replayButton.disabled = false;
    runButton.disabled = false;
  }
});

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
