import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useState } from "react";

import { hubApi } from "@/api/hub";

const SERVICES = ["gmail", "discord", "slack", "github", "notion", "calendar", "drive", "instagram"] as const;

const fmt = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "—");

const Home = () => {
  const queryClient = useQueryClient();
  const [activeService, setActiveService] = useState<string | null>(null);
  const [chatInput, setChatInput] = useState("");

  const services = useQuery({ queryKey: ["services"], queryFn: hubApi.services, refetchInterval: 30_000 });
  const digest = useQuery({ queryKey: ["digest"], queryFn: hubApi.latestDigest });
  const items = useQuery({ queryKey: ["items", activeService], queryFn: () => hubApi.items(activeService, 50) });
  const history = useQuery({ queryKey: ["chat"], queryFn: hubApi.chatHistory });
  const pending = useQuery({ queryKey: ["actions", "pending"], queryFn: () => hubApi.actions("pending"), refetchInterval: 15_000 });

  const sync = useMutation({
    mutationFn: hubApi.startSync,
    onSuccess: () => {
      void queryClient.invalidateQueries();
    },
  });
  const generateDigest = useMutation({
    mutationFn: hubApi.generateDigest,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["digest"] }),
  });
  const chat = useMutation({
    mutationFn: hubApi.chat,
    onSuccess: () => {
      setChatInput("");
      void queryClient.invalidateQueries({ queryKey: ["chat"] });
      void queryClient.invalidateQueries({ queryKey: ["actions"] });
    },
  });
  const approve = useMutation({
    mutationFn: hubApi.approve,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["actions"] }),
  });
  const reject = useMutation({
    mutationFn: hubApi.reject,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["actions"] }),
  });

  return (
    <main className="mx-auto flex min-h-screen max-w-6xl flex-col gap-6 p-6">
      <header className="flex items-center justify-between">
        <div>
          <p className="text-sm text-neutral-500">Personal hub</p>
          <h1 className="text-3xl font-semibold">Life Hub</h1>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            className="rounded bg-neutral-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
            onClick={() => sync.mutate()}
            disabled={sync.isPending}
          >
            {sync.isPending ? "Syncing…" : "Sync now"}
          </button>
          <button
            type="button"
            className="rounded border border-neutral-300 px-4 py-2 text-sm font-medium disabled:opacity-50"
            onClick={() => generateDigest.mutate()}
            disabled={generateDigest.isPending}
          >
            {generateDigest.isPending ? "Generating…" : "New digest"}
          </button>
        </div>
      </header>

      <section className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {SERVICES.map((service) => {
          const status = services.data?.find((entry) => entry.service === service);
          const dot =
            status?.ok === true ? "bg-emerald-500" : status?.ok === false ? "bg-red-500" : "bg-neutral-300";
          return (
            <button
              key={service}
              type="button"
              onClick={() => setActiveService(activeService === service ? null : service)}
              className={`rounded-lg border p-3 text-left ${
                activeService === service ? "border-neutral-900" : "border-neutral-200"
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="font-medium capitalize">{service}</span>
                <span className={`h-2.5 w-2.5 rounded-full ${dot}`} />
              </div>
              <p className="mt-1 text-xs text-neutral-500">{status?.item_count ?? 0} items · {fmt(status?.last_synced_at ?? null)}</p>
              {status?.error ? <p className="mt-1 truncate text-xs text-red-600">{status.error}</p> : null}
            </button>
          );
        })}
      </section>

      <section className="rounded-lg border border-neutral-200 p-4">
        <h2 className="mb-2 text-lg font-semibold">Daily digest</h2>
        {digest.data ? (
          <article className="prose prose-sm max-w-none whitespace-pre-wrap text-sm leading-relaxed">
            {digest.data.content}
          </article>
        ) : (
          <p className="text-sm text-neutral-500">No digest yet — generate one once services sync.</p>
        )}
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-lg border border-neutral-200 p-4">
          <h2 className="mb-2 text-lg font-semibold">Activity{activeService ? ` · ${activeService}` : ""}</h2>
          <ul className="flex max-h-96 flex-col gap-2 overflow-y-auto">
            {items.data?.map((item) => (
              <li key={item.id} className="rounded border border-neutral-100 p-2 text-sm">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium">
                    {item.title || item.kind} <span className="text-xs text-neutral-400">[{item.service}/{item.kind}]</span>
                  </span>
                  <span className="shrink-0 text-xs text-neutral-400">{fmt(item.occurred_at)}</span>
                </div>
                {item.body ? <p className="mt-1 line-clamp-2 text-neutral-600">{item.body}</p> : null}
                {item.author ? <p className="text-xs text-neutral-400">from {item.author}</p> : null}
              </li>
            )) ?? null}
            {items.data?.length === 0 ? <li className="text-sm text-neutral-500">No items yet.</li> : null}
          </ul>
        </section>

        <div className="flex flex-col gap-6">
          <section className="rounded-lg border border-neutral-200 p-4">
            <h2 className="mb-2 text-lg font-semibold">Chat with your hub</h2>
            <ul className="mb-3 flex max-h-64 flex-col gap-2 overflow-y-auto">
              {history.data?.map((message) => (
                <li
                  key={message.id}
                  className={`rounded p-2 text-sm ${
                    message.role === "user" ? "self-end bg-neutral-900 text-white" : "self-start bg-neutral-100"
                  }`}
                >
                  {message.content}
                </li>
              ))}
            </ul>
            <form
              className="flex gap-2"
              onSubmit={(event) => {
                event.preventDefault();
                if (chatInput.trim()) chat.mutate(chatInput.trim());
              }}
            >
              <input
                value={chatInput}
                onChange={(event) => setChatInput(event.target.value)}
                placeholder="Ask about your data, or ask it to draft a reply…"
                className="flex-1 rounded border border-neutral-300 px-3 py-2 text-sm"
              />
              <button
                type="submit"
                className="rounded bg-neutral-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
                disabled={chat.isPending}
              >
                {chat.isPending ? "…" : "Send"}
              </button>
            </form>
          </section>

          <section className="rounded-lg border border-neutral-200 p-4">
            <h2 className="mb-2 text-lg font-semibold">Pending actions</h2>
            <ul className="flex flex-col gap-2">
              {pending.data?.map((draft) => (
                <li key={draft.id} className="rounded border border-neutral-100 p-2 text-sm">
                  <p className="font-medium">
                    {draft.kind} · {draft.service}
                  </p>
                  <pre className="overflow-x-auto text-xs text-neutral-600">{JSON.stringify(draft.payload, null, 2)}</pre>
                  <div className="mt-2 flex gap-2">
                    <button
                      type="button"
                      className="rounded bg-emerald-600 px-3 py-1 text-xs font-medium text-white disabled:opacity-50"
                      onClick={() => approve.mutate(draft.id)}
                      disabled={approve.isPending}
                    >
                      Approve & send
                    </button>
                    <button
                      type="button"
                      className="rounded border border-neutral-300 px-3 py-1 text-xs font-medium"
                      onClick={() => reject.mutate(draft.id)}
                      disabled={reject.isPending}
                    >
                      Reject
                    </button>
                  </div>
                </li>
              ))}
              {pending.data?.length === 0 ? <li className="text-sm text-neutral-500">No pending actions.</li> : null}
            </ul>
          </section>
        </div>
      </div>
    </main>
  );
};

export const Route = createFileRoute("/")({
  staticData: { landing: true },
  component: Home,
});
