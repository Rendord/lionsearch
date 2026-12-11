export const REDACTED = "[REDACTED]";

// `X-Subscription-Token: abc`, `"x-subscription-token": "abc"`, `x-subscription-token=abc`
const HEADER_RE = /(x-subscription-token["']?\s*[:=]\s*["']?)([^\s"',}&]+)/gi;
const MIN_SECRET_LEN = 4;

/** Removes known secret values and `X-Subscription-Token` header values from text. */
export class Redactor {
  #secrets: string[] = [];

  constructor(secrets: string[] = []) {
    secrets.forEach((s) => this.add(s));
  }

  add(secret: string | null | undefined): void {
    if (secret && secret.length >= MIN_SECRET_LEN && !this.#secrets.includes(secret)) {
      this.#secrets.push(secret);
      this.#secrets.sort((a, b) => b.length - a.length);
    }
  }

  redact(text: string): string {
    let out = text.replace(HEADER_RE, (_m, prefix: string) => prefix + REDACTED);
    for (const s of this.#secrets) out = out.split(s).join(REDACTED);
    return out;
  }

  toString(): string {
    return `Redactor(secrets=${this.#secrets.length})`;
  }
}
