"use client";

import { ButtonGlass } from "@/components/glass/ui/button-glass";
import { ModalGlass } from "@/components/glass/ui/modal-glass";
import { CloudSun } from "lucide-react";
import { useState } from "react";
import { get } from "@/lib/api";
import { Notice } from "./ui";

type Check = {
  position: string;
  report_date: string;
  period_utc: string;
  model_beaufort_range: [number, number];
  model_beaufort_at_noon: number | null;
  model_wave_range_m: [number, number] | null;
  model_wave_at_noon_m: number | null;
  model_good_weather_hours: number;
  hours_checked: number;
  reported_beaufort?: number;
  beaufort_check?: string;
  reported_wave_m?: number;
  wave_check?: string;
  good_weather_day_as_reported: boolean | null;
  good_weather_day_in_model: boolean;
  claim_impact?: string;
  tolerance: string;
  sources: { wind_model: string; wave_model: string; wind_grid_km: number | null; wave_grid_km: number | null };
  note: string;
  attribution: string;
};

const tone = (verdict?: string) => (verdict?.startsWith("consistent") ? "text-ok" : "text-warning");

function Row({ label, reported, model, verdict }: { label: string; reported: string; model: string; verdict?: string }) {
  return (
    <div className="grid grid-cols-[7rem_1fr] gap-x-4 gap-y-0.5 py-2 sm:grid-cols-[7rem_6rem_1fr_auto]">
      <span className="font-medium">{label}</span>
      <span className="num">Reported {reported}</span>
      <span className="num text-muted">Model {model}</span>
      {verdict && <span className={`font-medium ${tone(verdict)}`}>{verdict}</span>}
    </div>
  );
}

/** Compares a noon report's Beaufort force and wave height with model weather at the reported position. */
export function WeatherCheckButton({ reportId }: { reportId: number }) {
  const [open, setOpen] = useState(false);
  const [res, setRes] = useState<Check | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      setRes(await get<Check>(`/api/reports/${reportId}/weather-check`));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <ModalGlass.Root
      size="lg"
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (o && !res) load();
      }}
    >
      <ModalGlass.Trigger asChild>
        <ButtonGlass variant="secondary" size="sm">
          <CloudSun size={14} aria-hidden /> Check reported weather
        </ButtonGlass>
      </ModalGlass.Trigger>
      <ModalGlass.Content className="w-[min(640px,94vw)]">
        <ModalGlass.Header>
          <ModalGlass.Title className="display text-lg font-semibold">Reported weather against model weather</ModalGlass.Title>
        </ModalGlass.Header>
        <ModalGlass.Description className="mb-3 text-sm text-muted">
          The 24 hours before local noon at the reported position, from Open-Meteo. No model is used to write this; it is a direct comparison.
        </ModalGlass.Description>
        {loading && (
          <p className="py-10 text-center text-sm text-muted" role="status">
            Fetching model weather…
          </p>
        )}
        {error && <Notice tone="error">{error}</Notice>}
        {res && !loading && (
          <div className="space-y-3 text-sm">
            <p className="num text-muted">
              {res.position} · {res.period_utc} UTC
            </p>
            <div className="divide-y divide-[var(--contour)]">
              {res.reported_beaufort != null && (
                <Row
                  label="Beaufort"
                  reported={`BF${res.reported_beaufort}`}
                  model={`BF${res.model_beaufort_range[0]} to ${res.model_beaufort_range[1]}`}
                  verdict={res.beaufort_check}
                />
              )}
              {res.reported_wave_m != null && res.model_wave_range_m && (
                <Row
                  label="Wave height"
                  reported={`${res.reported_wave_m} m`}
                  model={`${res.model_wave_range_m[0]} to ${res.model_wave_range_m[1]} m`}
                  verdict={res.wave_check}
                />
              )}
              <Row
                label="Good weather"
                reported={res.good_weather_day_as_reported == null ? "n/a" : res.good_weather_day_as_reported ? "yes" : "no"}
                model={`${res.model_good_weather_hours} of ${res.hours_checked} hours`}
              />
            </div>
            {res.claim_impact && <Notice tone="warning">{res.claim_impact}</Notice>}
            <p className="text-xs text-muted">
              {res.tolerance} Wind: {res.sources.wind_model}
              {res.sources.wind_grid_km != null && `, grid point ${res.sources.wind_grid_km} km away`}. Waves: {res.sources.wave_model}
              {res.sources.wave_grid_km != null && `, ${res.sources.wave_grid_km} km away`}. {res.note}
            </p>
            <p className="text-xs text-muted">{res.attribution}</p>
          </div>
        )}
      </ModalGlass.Content>
    </ModalGlass.Root>
  );
}
