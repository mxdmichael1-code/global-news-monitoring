/**
 * Cloudflare Worker entry point / Cloudflare Worker 入口。
 *
 * Requests for optimized images are handled here; every other request is
 * delegated to vinext's generated App Router handler. The Python FastAPI
 * service is a separate process reached by browser-side API clients and is not
 * mounted inside this Worker. / 图片以外的请求交给 vinext；FastAPI 独立运行。
 */
import { handleImageOptimization, DEFAULT_DEVICE_SIZES, DEFAULT_IMAGE_SIZES } from "vinext/server/image-optimization";
import handler from "vinext/server/app-router-entry";

/** Runtime bindings supplied by Cloudflare rather than created in application code. */
interface Env {
  /** Compiled static files such as JavaScript, CSS, map JSON, and icons. */
  ASSETS: Fetcher;
  /** Optional edge database binding; unrelated to the FastAPI SQLAlchemy DB. */
  DB: D1Database;
  /** Cloudflare Images binding used only by the optimization route below. */
  IMAGES: {
    input(stream: ReadableStream): {
      transform(options: Record<string, unknown>): {
        output(options: { format: string; quality: number }): Promise<{ response(): Response }>;
      };
    };
  };
}

/** Minimum lifecycle API that vinext needs from the Worker runtime. */
interface ExecutionContext {
  waitUntil(promise: Promise<unknown>): void;
  passThroughOnException(): void;
}

// Image security config / 图片安全配置：SVG files normally bypass this
// optimizer and are served as static assets. To proxy SVGs intentionally, set
// dangerouslyAllowSVG in the Next configuration and add the matching image
// config here. / 默认直接提供 SVG；只有明确启用后才通过优化器代理。
// const imageConfig: ImageConfig = { dangerouslyAllowSVG: true };

const worker = {
  /** Route one request through image optimization or the generated application handler. */
  async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    const url = new URL(request.url);

    // vinext emits this URL for Next-style image optimization requests.
    if (url.pathname === "/_vinext/image") {
      // Only the framework's known responsive widths are accepted, preventing
      // arbitrary transform sizes. / 仅允许框架预定义的响应式图片宽度。
      const allowedWidths = [...DEFAULT_DEVICE_SIZES, ...DEFAULT_IMAGE_SIZES];
      return handleImageOptimization(request, {
        // Read the original image from the same deployment's static assets.
        fetchAsset: (path) => env.ASSETS.fetch(new Request(new URL(path, request.url))),
        // Delegate resizing/encoding to Cloudflare's native image pipeline.
        transformImage: async (body, { width, format, quality }) => {
          const result = await env.IMAGES.input(body).transform(width > 0 ? { width } : {}).output({ format, quality });
          return result.response();
        },
      }, allowedWidths);
    }

    // Pages, React Server Components, and application routes continue through
    // the generated vinext App Router. / 其余请求进入生成的应用路由。
    return handler.fetch(request, env, ctx);
  },
};

export default worker;
