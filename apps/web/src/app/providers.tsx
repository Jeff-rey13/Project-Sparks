"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ThemeProvider, useTheme } from "@/lib/theme-context";

type AskContext = { voyage?: string; date?: string; page?: string };
type AskState = {
  open: boolean;
  prefill: string | null;
  context: AskContext;
  openAsk: (prefill?: string, context?: AskContext) => void;
  closeAsk: () => void;
  setPageContext: (c: AskContext) => void;
};

const AskCtx = createContext<AskState | null>(null);

export function useAsk(): AskState {
  const v = useContext(AskCtx);
  if (!v) throw new Error("useAsk outside Providers");
  return v;
}

/** Sparks has no theme switch: the glass theme follows the OS colour scheme (dark = "glass", light = "light"). */
function FollowColorScheme() {
  const { setTheme } = useTheme();
  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () => setTheme(mq.matches ? "glass" : "light");
    apply();
    mq.addEventListener("change", apply);
    return () => mq.removeEventListener("change", apply);
  }, [setTheme]);
  return null;
}

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(
    () => new QueryClient({ defaultOptions: { queries: { staleTime: 30_000, refetchOnWindowFocus: false, retry: 1 } } }),
  );
  const [open, setOpen] = useState(false);
  const [prefill, setPrefill] = useState<string | null>(null);
  const [context, setContext] = useState<AskContext>({});
  const openAsk = useCallback((p?: string, c?: AskContext) => {
    setPrefill(p ?? null);
    if (c) setContext((prev) => ({ ...prev, ...c }));
    setOpen(true);
  }, []);
  const closeAsk = useCallback(() => setOpen(false), []);
  const setPageContext = useCallback((c: AskContext) => setContext(c), []);
  const value = useMemo(
    () => ({ open, prefill, context, openAsk, closeAsk, setPageContext }),
    [open, prefill, context, openAsk, closeAsk, setPageContext],
  );
  return (
    <ThemeProvider defaultTheme="light" storageKey="sparks-theme">
      <FollowColorScheme />
      <QueryClientProvider client={client}>
        <AskCtx.Provider value={value}>{children}</AskCtx.Provider>
      </QueryClientProvider>
    </ThemeProvider>
  );
}
