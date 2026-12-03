/** Cloudflare bindings available to modules that use `cloudflare:workers`. */
declare namespace Cloudflare {
  interface Env {
    /** Optional D1 database used only by the edge-hosting integration. */
    DB?: D1Database;
  }
}
