import type { NextFunction, Request, Response } from 'express';

interface Window {
  count: number;
  resetAt: number;
}

export interface RateLimitOptions {
  /** Requests allowed per client IP per window (0 or less = no limit). */
  max: number;
  /** Window length in ms (default 60 000). */
  windowMs?: number;
  /** Paths (relative to the mount point) that are never counted, e.g. health checks. */
  skip?: (req: Request) => boolean;
}

/**
 * Lightweight in-memory fixed-window rate limiter per client IP (no dependencies).
 * Over the limit it answers HTTP 429 with `Retry-After`. Counters live in this process
 * only, which is fine for a single Render instance. Behind a proxy set Express
 * `trust proxy` (TRUST_PROXY) so `req.ip` is the real client address.
 */
export function rateLimit(options: RateLimitOptions) {
  const windowMs = options.windowMs ?? 60_000;
  const windows = new Map<string, Window>();

  // Drop expired windows so the map cannot grow without bound.
  const sweep = setInterval(() => {
    const now = Date.now();
    for (const [ip, w] of windows) if (w.resetAt <= now) windows.delete(ip);
  }, windowMs);
  sweep.unref();

  return (req: Request, res: Response, next: NextFunction): void => {
    if (options.max <= 0 || req.method === 'OPTIONS' || options.skip?.(req)) {
      next();
      return;
    }
    const now = Date.now();
    const ip = req.ip ?? req.socket.remoteAddress ?? 'unknown';
    let w = windows.get(ip);
    if (!w || w.resetAt <= now) {
      w = { count: 0, resetAt: now + windowMs };
      windows.set(ip, w);
    }
    w.count++;
    const resetSeconds = Math.max(1, Math.ceil((w.resetAt - now) / 1000));
    res.setHeader('RateLimit-Limit', String(options.max));
    res.setHeader('RateLimit-Remaining', String(Math.max(0, options.max - w.count)));
    res.setHeader('RateLimit-Reset', String(resetSeconds));
    if (w.count > options.max) {
      res.setHeader('Retry-After', String(resetSeconds));
      res.status(429).json({ error: 'Too many requests. Please slow down and try again shortly.' });
      return;
    }
    next();
  };
}
