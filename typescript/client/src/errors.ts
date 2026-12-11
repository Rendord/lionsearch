export const ERROR_KINDS = [
  "rate_limited",
  "upstream_error",
  "timeout",
  "invalid_args",
  "fetch_blocked",
] as const;

export type ErrorKind = (typeof ERROR_KINDS)[number];

/** A failure with a stable machine-readable `kind` and an actionable message (never contains the API key). */
export class LionSearchError extends Error {
  readonly kind: ErrorKind;
  readonly status: number | undefined;

  constructor(kind: ErrorKind, message: string, status?: number) {
    super(message);
    this.name = "LionSearchError";
    this.kind = kind;
    this.status = status;
  }

  override toString(): string {
    return `${this.kind}: ${this.message}`;
  }
}
