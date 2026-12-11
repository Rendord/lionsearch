/** MCP wiring (stdio) and process lifecycle. */
import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";
import { LionSearch, Redactor, type LionSearchOptions } from "@rendord/lionsearch";
import { App, newId } from "./app.js";
import { defaultDbPath, logLevel } from "./config.js";
import { Store, connect } from "./db.js";
import { Logger } from "./logs.js";
import { TOOLS } from "./tools-def.js";
import { VERSION } from "./version.js";

/** Create the app from the environment. Exits with a clear message if misconfigured. */
export function buildApp(): App {
  const apiKey = (process.env["BRAVE_SEARCH_API_KEY"] ?? "").trim();
  if (!apiKey) {
    process.stderr.write(
      "lionsearch-mcp: BRAVE_SEARCH_API_KEY is not set. Set it in the MCP server's env block or " +
        "launch through scripts/with-keychain-key.\n",
    );
    process.exit(2);
  }
  const redactor = new Redactor([apiKey]);
  const sessionId = newId("sess");
  const logger = new Logger(sessionId, redactor, logLevel());
  const opts: LionSearchOptions = { apiKey };
  const baseUrl = process.env["LIONSEARCH_BRAVE_BASE_URL"];
  if (baseUrl) opts.baseUrl = baseUrl;
  if (process.env["LIONSEARCH_UNSAFE_ALLOW_PRIVATE_NETWORKS"] === "1") {
    // Test hook only; see docs/decisions.md.
    opts.allowPrivateNetworks = true;
    logger.warn("unsafe_private_networks_enabled");
  }
  const client = new LionSearch(opts);
  const store = new Store(connect(defaultDbPath()), redactor);
  const app = new App({ client, store, logger, redactor, sessionId });
  app.startSession();
  return app;
}

export function createServer(app: App): Server {
  const server = new Server({ name: "lionsearch", version: VERSION }, { capabilities: { tools: {} } });
  server.setRequestHandler(ListToolsRequestSchema, async () => ({
    tools: TOOLS.map((t) => ({ name: t.name, description: t.description, inputSchema: t.inputSchema as { type: "object" } })),
  }));
  server.setRequestHandler(CallToolRequestSchema, async (req) => {
    const result = await app.call(req.params.name, req.params.arguments);
    return { content: [{ type: "text" as const, text: result.text }], isError: result.isError };
  });
  return server;
}

export async function serve(): Promise<void> {
  const app = buildApp();
  const server = createServer(app);
  // The protocol owns stdout. Anything else that prints goes to stderr.
  /* eslint-disable no-console */
  console.log = console.error;
  console.info = console.error;
  console.debug = console.error;
  /* eslint-enable no-console */
  const transport = new StdioServerTransport();
  const shutdown = async () => {
    app.logger.info("session_end");
    try {
      await server.close();
      app.store.close();
    } finally {
      process.exit(0);
    }
  };
  process.on("SIGINT", () => void shutdown());
  process.on("SIGTERM", () => void shutdown());
  process.stdin.on("end", () => void shutdown());
  await server.connect(transport);
  app.logger.info("server_ready");
}
