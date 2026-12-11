import http from "node:http";
import type { AddressInfo } from "node:net";

export interface Route {
  status?: number;
  type?: string;
  body?: string | Buffer;
  headers?: Record<string, string>;
}

export class LocalServer {
  routes = new Map<string, Route>();
  hits: string[] = [];
  readonly server: http.Server;
  port = 0;

  constructor() {
    this.server = http.createServer((req, res) => {
      const path = (req.url ?? "").split("?")[0] ?? "";
      this.hits.push(path);
      this.lastHeaders = req.headers;
      const r = this.routes.get(path) ?? { status: 404, type: "text/plain", body: "nope" };
      const body = r.body ?? "";
      res.writeHead(r.status ?? 200, {
        "Content-Type": r.type ?? "text/html; charset=utf-8",
        "Content-Length": Buffer.byteLength(body),
        ...r.headers,
      });
      res.end(body);
    });
  }
  lastHeaders: http.IncomingHttpHeaders = {};

  async start(): Promise<this> {
    await new Promise<void>((r) => this.server.listen(0, "127.0.0.1", r));
    this.port = (this.server.address() as AddressInfo).port;
    return this;
  }
  get base(): string {
    return `http://127.0.0.1:${this.port}`;
  }
  add(path: string, body: string | Buffer, route: Omit<Route, "body"> = {}): void {
    this.routes.set(path, { body, ...route });
  }
  async stop(): Promise<void> {
    this.server.closeAllConnections();
    await new Promise<void>((r) => this.server.close(() => r()));
  }
}
