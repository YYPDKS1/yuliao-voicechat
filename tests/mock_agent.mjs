// Mock external agent used by tests and development E2E.
// Prints a streaming reply that includes the received prompt.
const prompt = process.argv.slice(2).join(" ");
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

if (prompt.includes("AGENT_FAIL")) {
  process.stderr.write("模拟 Agent 执行失败\n");
  process.exit(2);
}
if (prompt.includes("AGENT_SLEEP")) {
  process.stdout.write("[外部 Agent] 开始慢任务\n");
  await sleep(60000);
  process.exit(0);
}
process.stdout.write(`[外部 Agent] 收到任务：${prompt.slice(0, 120)}\n`);
await sleep(80);
process.stdout.write("正在执行任务…\n");
await sleep(120);
process.stdout.write("任务完成。\n");
