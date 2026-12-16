"use client";
// frontend/app/mcp/callback/page.tsx — where the MCP server's consent screen sends the browser back.
//
// The authorization server redirects here with `code` and `state` only. The backend authenticates
// with the Bearer header the app adds, which a redirect cannot carry, so this page posts the pair
// with the user's own session and then returns them to where they started (lib/api/mcp.ts).
import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ApiError } from "@/lib/api/client";
import { errorMessage } from "@/lib/api/errorMessage";
import { finishMcpConnect, takeMcpReturn } from "@/lib/api/mcp";
import { useT } from "@/lib/i18n/provider";

// Next requires useSearchParams() inside a Suspense boundary, or the build fails (app/login/page.tsx).
export default function McpCallbackPage() {
  return (
    <Suspense fallback={null}>
      <Callback />
    </Suspense>
  );
}

function Callback() {
  const t = useT();
  const router = useRouter();
  const params = useSearchParams();
  const [status, setStatus] = useState<"working" | "done" | "failed">("working");
  const [message, setMessage] = useState<string | null>(null);
  const [back, setBack] = useState("/");
  // Strict mode runs effects twice in development; the code is single-use, so post it once.
  const posted = useRef(false);

  useEffect(() => {
    if (posted.current) return;
    posted.current = true;
    const target = takeMcpReturn();
    setBack(target);
    const code = params.get("code");
    const state = params.get("state");
    if (params.get("error") || !code || !state) {
      setStatus("failed");
      setMessage(t("mcp.callbackDenied"));
      return;
    }
    finishMcpConnect(state, code)
      .then(() => {
        setStatus("done");
        router.replace(target);
      })
      .catch((err) => {
        setStatus("failed");
        setMessage(err instanceof ApiError ? errorMessage(t, err.detail) : t("err.generic"));
      });
  }, [params, router, t]);

  return (
    <main className="mx-auto max-w-md px-6 py-16 text-center">
      {status === "working" && <p className="text-sm text-slate-500">{t("mcp.callbackWorking")}</p>}
      {status === "done" && <p className="text-sm text-emerald-700">{t("mcp.callbackDone")}</p>}
      {status === "failed" && (
        <>
          <h1 className="text-lg font-bold">{t("mcp.callbackFailed")}</h1>
          {message && <p role="alert" className="mt-2 text-sm text-rose-700">{message}</p>}
          <button type="button" onClick={() => router.replace(back)}
                  className="mt-6 rounded-lg bg-violet-600 px-4 py-2 text-sm text-white hover:bg-violet-700">
            {t("mcp.callbackBack")}
          </button>
        </>
      )}
    </main>
  );
}
