"use client";

import { useState } from "react";
import { Albie } from "@/components/Albie";
import { SheetGlass } from "@/components/glass/ui/sheet-glass";
import { useAsk } from "@/app/providers";
import { Chat } from "./Chat";

export function AskSheet() {
  const { open, closeAsk, prefill, context } = useAsk();
  const [busy, setBusy] = useState(false);
  return (
    <SheetGlass.Root open={open} onOpenChange={(o) => !o && closeAsk()}>
      <SheetGlass.Content side="right" className="flex w-full max-w-xl flex-col px-5 py-4 sm:max-w-xl">
        <SheetGlass.Header className="mb-3 flex-row items-center gap-3 p-0">
          <Albie size={46} busy={busy} />
          <SheetGlass.Title className="display text-lg font-semibold">Ask Sparks</SheetGlass.Title>
          <SheetGlass.Description className="sr-only">Ask questions about the ship’s data. Answers show their working.</SheetGlass.Description>
        </SheetGlass.Header>
        <div className="min-h-0 flex-1">
          <Chat compact prefill={prefill} context={context} onBusyChange={setBusy} />
        </div>
      </SheetGlass.Content>
    </SheetGlass.Root>
  );
}
