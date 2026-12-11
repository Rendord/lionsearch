/**
 * Outbound-request policy for fetching arbitrary URLs.
 *
 * Only public http/https destinations are allowed. Literal IPs are checked up
 * front; hostnames are checked inside the socket `lookup` hook, i.e. against
 * the very address the connection is made to, which defeats DNS rebinding.
 */
import { BlockList, isIP } from "node:net";
import dns from "node:dns";
import { LionSearchError } from "./errors.js";

const V4_BLOCKED: [string, number][] = [
  ["0.0.0.0", 8],
  ["10.0.0.0", 8],
  ["100.64.0.0", 10],
  ["127.0.0.0", 8],
  ["169.254.0.0", 16],
  ["172.16.0.0", 12],
  ["192.0.0.0", 24],
  ["192.0.2.0", 24],
  ["192.168.0.0", 16],
  ["198.18.0.0", 15],
  ["198.51.100.0", 24],
  ["203.0.113.0", 24],
  ["224.0.0.0", 4],
  ["240.0.0.0", 4],
];
const V6_BLOCKED: [string, number][] = [
  ["::", 128],
  ["::1", 128],
  ["64:ff9b:1::", 48],
  ["100::", 64],
  ["2001::", 23],
  ["2001:db8::", 32],
  ["3fff::", 20],
  ["fc00::", 7],
  ["fe80::", 10],
  ["ff00::", 8],
];

const v4List = new BlockList();
for (const [a, p] of V4_BLOCKED) v4List.addSubnet(a, p, "ipv4");
const v6List = new BlockList();
for (const [a, p] of V6_BLOCKED) v6List.addSubnet(a, p, "ipv6");

/** Expand an IPv6 literal into 8 16-bit groups. */
function expandV6(addr: string): number[] | undefined {
  let s = addr.split("%")[0] ?? addr;
  const lastColon = s.lastIndexOf(":");
  const tail = s.slice(lastColon + 1);
  if (tail.includes(".")) {
    const o = tail.split(".").map(Number);
    if (o.length !== 4 || o.some((n) => !Number.isInteger(n) || n < 0 || n > 255)) return undefined;
    s = `${s.slice(0, lastColon + 1)}${(((o[0] ?? 0) << 8) | (o[1] ?? 0)).toString(16)}:${(((o[2] ?? 0) << 8) | (o[3] ?? 0)).toString(16)}`;
  }
  const halves = s.split("::");
  if (halves.length > 2) return undefined;
  const head = halves[0] ? halves[0].split(":") : [];
  const rest = halves.length === 2 ? (halves[1] ? (halves[1] as string).split(":") : []) : [];
  const fill = halves.length === 2 ? 8 - head.length - rest.length : 0;
  if (fill < 0 || (halves.length === 1 && head.length !== 8)) return undefined;
  const groups = [...head, ...Array<string>(fill).fill("0"), ...rest].map((g) => parseInt(g, 16));
  return groups.length === 8 && groups.every((n) => Number.isInteger(n) && n >= 0 && n <= 0xffff)
    ? groups
    : undefined;
}

function v4FromGroups(hi: number, lo: number): string {
  return `${hi >> 8}.${hi & 255}.${lo >> 8}.${lo & 255}`;
}

/** True only for globally routable unicast addresses. */
export function isPublicAddress(address: string): boolean {
  const family = isIP(address);
  if (family === 4) return !v4List.check(address, "ipv4");
  if (family !== 6) return false;
  const g = expandV6(address);
  if (!g) return false;
  const [g0, g1, g2, g3, g4, g5, g6, g7] = g as [number, number, number, number, number, number, number, number];
  if (g0 === 0 && g1 === 0 && g2 === 0 && g3 === 0 && g4 === 0 && g5 === 0xffff) {
    return isPublicAddress(v4FromGroups(g6, g7)); // ::ffff:a.b.c.d
  }
  if (g0 === 0x64 && g1 === 0xff9b && g2 === 0 && g3 === 0 && g4 === 0 && g5 === 0) {
    return isPublicAddress(v4FromGroups(g6, g7)); // 64:ff9b::/96 NAT64
  }
  if (g0 === 0x2002 && !isPublicAddress(v4FromGroups(g1, g2))) return false; // 6to4
  if (g0 === 0x2001 && g1 === 0) return false; // Teredo
  return !v6List.check(expandedToString(g), "ipv6");
}

function expandedToString(g: number[]): string {
  return g.map((n) => n.toString(16)).join(":");
}

export interface GuardOptions {
  /** Disable the policy entirely (tests/dev only). */
  allowPrivateNetworks?: boolean;
  /** Exact addresses exempted from the policy (tests/dev only). */
  allowAddresses?: Iterable<string>;
}

export class NetGuard {
  readonly #allowAll: boolean;
  readonly #allow: Set<string>;

  constructor(opts: GuardOptions = {}) {
    this.#allowAll = opts.allowPrivateNetworks ?? false;
    this.#allow = new Set(opts.allowAddresses ?? []);
  }

  addressOk(address: string): boolean {
    return this.#allowAll || this.#allow.has(address) || isPublicAddress(address);
  }

  /** Validate scheme/credentials/literal host before any network activity. */
  checkUrl(url: string): URL {
    let u: URL;
    try {
      u = new URL(url);
    } catch {
      throw new LionSearchError("invalid_args", `not a valid URL: ${JSON.stringify(url)}`);
    }
    if (u.protocol !== "http:" && u.protocol !== "https:") {
      throw new LionSearchError(
        "fetch_blocked",
        `only http and https URLs are allowed (got '${u.protocol.replace(":", "")}')`,
      );
    }
    if (u.username || u.password) {
      throw new LionSearchError("fetch_blocked", "URLs with embedded credentials are not allowed");
    }
    if (!u.hostname) throw new LionSearchError("invalid_args", `URL has no host: ${JSON.stringify(url)}`);
    const literal = u.hostname.startsWith("[") ? u.hostname.slice(1, -1) : u.hostname;
    if (isIP(literal) && !this.addressOk(literal)) throw this.blocked(literal, literal);
    return u;
  }

  blocked(host: string, address: string): LionSearchError {
    return new LionSearchError(
      "fetch_blocked",
      `${host} resolves to a non-public address (${address}); private, loopback and link-local destinations are not allowed`,
    );
  }

  /** A `net.connect`-compatible lookup that refuses non-public addresses. */
  readonly lookup = (
    hostname: string,
    options: dns.LookupOptions,
    callback: (err: NodeJS.ErrnoException | null, address: string | dns.LookupAddress[], family?: number) => void,
  ): void => {
    dns.lookup(hostname, { ...options, all: true }, (err, addresses) => {
      if (err) {
        callback(new LionSearchError("upstream_error", `could not resolve host '${hostname}'`) as unknown as NodeJS.ErrnoException, "");
        return;
      }
      const list = addresses as dns.LookupAddress[];
      for (const a of list) {
        if (!this.addressOk(a.address)) {
          callback(this.blocked(hostname, a.address) as unknown as NodeJS.ErrnoException, "");
          return;
        }
      }
      if (options.all) callback(null, list);
      else callback(null, list[0]?.address ?? "", list[0]?.family);
    });
  };
}
