import { ArrowClockwise, CheckCircle, LinkSimple, WarningCircle } from '@phosphor-icons/react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { isAxiosError } from 'axios';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { activateChatGPTProfile, getChatGPTConnection } from '@/services/api';

const connectionKey = ['chatgpt-connection'] as const;

export default function ChatGPTConnectionPage() {
  const queryClient = useQueryClient();
  const connection = useQuery({ queryKey: connectionKey, queryFn: getChatGPTConnection, retry: false });
  const activate = useMutation({
    mutationFn: activateChatGPTProfile,
    onSuccess: (data) => {
      queryClient.setQueryData(connectionKey, data);
      toast.success('ChatGPT connection switched. The next WhatsApp question will use it.');
    },
    onError: (error) => {
      const detail = isAxiosError<{ detail?: string }>(error) ? error.response?.data?.detail : undefined;
      toast.error(detail ?? 'Could not switch the ChatGPT connection.');
    },
  });

  const data = connection.data;
  const configured = data?.configured ? data : undefined;
  const active = configured?.profiles.find((profile) => profile.id === configured.active_profile);

  return (
    <main className="mx-auto max-w-3xl space-y-5 px-4 py-6 sm:px-6 sm:py-9">
      <section className="overflow-hidden rounded-2xl border border-[rgb(var(--color-border))] bg-[rgb(var(--color-card))]">
        <div className="flex flex-wrap items-start justify-between gap-4 border-l-4 border-[rgb(var(--color-primary))] p-5 sm:p-7">
          <div className="space-y-2">
            <div className="flex items-center gap-2">
              <LinkSimple aria-hidden size={25} className="text-[rgb(var(--color-primary))]" />
              <h2 className="text-xl font-bold tracking-tight sm:text-2xl">ChatGPT connection</h2>
            </div>
            <p className="max-w-md text-sm text-[rgb(var(--color-muted-foreground))]">
              Choose which saved ChatGPT account powers the WhatsApp BI agent.
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={() => void connection.refetch()} disabled={connection.isFetching}>
            <ArrowClockwise aria-hidden size={16} />
            Refresh
          </Button>
        </div>
      </section>

      {connection.isPending && <p role="status">Loading connection…</p>}
      {connection.isError && (
        <p role="alert" className="flex items-center gap-2">
          <WarningCircle aria-hidden size={20} />
          The agent’s connection settings are unavailable. Try refreshing.
        </p>
      )}
      {data && !data.configured && (
        <p role="status" className="rounded-xl border border-[rgb(var(--color-border))] p-4 text-sm">
          Connection management needs to be enabled on the inventory backend and WhatsApp BI agent.
        </p>
      )}
      {configured && (
        <section className="rounded-2xl border border-[rgb(var(--color-border))] bg-[rgb(var(--color-card))]">
          <div className="space-y-2 border-b border-[rgb(var(--color-border))] p-5">
            <h3 className="font-semibold">Saved accounts</h3>
            <p className="text-sm text-[rgb(var(--color-muted-foreground))]">
              {configured.mode === 'chatgpt'
                ? <>Current connection <strong>{active?.label ?? 'None'}</strong></>
                : <>The agent is using an API-key model. Select a ChatGPT plan model on the server to switch accounts.</>}
              {configured.model && <> · Model <strong>{configured.model}</strong></>}
            </p>
          </div>
          {configured.profiles.length === 0 && (
            <p className="p-5 text-sm">Authorize an account locally and import its protected session on the agent host.</p>
          )}
          <ul className="divide-y divide-[rgb(var(--color-border))]">
            {configured.profiles.map((profile) => {
              const isActive = configured.mode === 'chatgpt' && configured.active_profile === profile.id;
              return (
                <li key={profile.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
                  <div>
                    <p className="font-medium">{profile.label}</p>
                    <p className="text-sm text-[rgb(var(--color-muted-foreground))]">
                      {profile.ready ? 'Plan permission saved' : 'Needs authorization'}
                    </p>
                  </div>
                  {isActive ? (
                    <span className="inline-flex items-center gap-1.5 text-sm font-medium">
                      <CheckCircle aria-hidden size={19} className="text-[rgb(var(--color-primary))]" />
                      Selected
                    </span>
                  ) : (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={configured.mode !== 'chatgpt' || !profile.ready || activate.isPending}
                      onClick={() => activate.mutate(profile.id)}
                    >
                      {activate.isPending && activate.variables === profile.id ? 'Switching…' : 'Use this account'}
                    </Button>
                  )}
                </li>
              );
            })}
          </ul>
          <p className="border-t border-[rgb(var(--color-border))] p-5 text-sm text-[rgb(var(--color-muted-foreground))]">
            New sign-ins and renewals start on the local computer. After the session is imported on the agent host,
            refresh this page to select it.
          </p>
        </section>
      )}
    </main>
  );
}
