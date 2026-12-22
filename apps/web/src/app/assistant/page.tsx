"use client";

import { useState } from "react";
import { Albie } from "@/components/Albie";
import { Chat } from "@/components/assistant/Chat";
import { PageHeader } from "@/components/ui";

export default function AssistantPage() {
  const [busy, setBusy] = useState(false);
  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader title="Ask Sparks">
        <Albie size={64} busy={busy} />
      </PageHeader>
      <Chat context={{ page: "Assistant" }} onBusyChange={setBusy} />
    </div>
  );
}
