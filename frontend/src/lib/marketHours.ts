export interface Exchange {
  id: string;
  label: string;
  tz: string;
  open: [number, number]; // [hour, minute] local
  close: [number, number];
}

export const EXCHANGES: Exchange[] = [
  { id: "NYSE", label: "NYSE · NASDAQ", tz: "America/New_York", open: [9, 30], close: [16, 0] },
  { id: "XETRA", label: "Madrid · XETRA", tz: "Europe/Madrid", open: [9, 0], close: [17, 30] },
  { id: "LSE", label: "Londres · LSE", tz: "Europe/London", open: [8, 0], close: [16, 30] },
];

export interface ExchangeState {
  exchange: Exchange;
  isOpen: boolean;
  localTime: string;
  /** Seconds until close when open, or until next open when closed. */
  secondsToChange: number;
}

function localParts(tz: string, now: Date) {
  const fmt = new Intl.DateTimeFormat("en-GB", {
    timeZone: tz,
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
  const p = Object.fromEntries(fmt.formatToParts(now).map((x) => [x.type, x.value]));
  const hour = Number(p.hour) % 24;
  return {
    weekday: p.weekday as string,
    secondsOfDay: hour * 3600 + Number(p.minute) * 60 + Number(p.second),
    text: `${String(hour).padStart(2, "0")}:${p.minute}:${p.second}`,
  };
}

const WEEKEND = new Set(["Sat", "Sun"]);
const DAY_ORDER = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function getExchangeState(ex: Exchange, now: Date | null): ExchangeState {
  if (!now) {
    return {
      exchange: ex,
      isOpen: false,
      localTime: "--:--:--",
      secondsToChange: 0,
    };
  }
  const { weekday, secondsOfDay, text } = localParts(ex.tz, now);
  const openS = ex.open[0] * 3600 + ex.open[1] * 60;
  const closeS = ex.close[0] * 3600 + ex.close[1] * 60;
  const isOpen = !WEEKEND.has(weekday) && secondsOfDay >= openS && secondsOfDay < closeS;

  if (isOpen) {
    return { exchange: ex, isOpen, localTime: text, secondsToChange: closeS - secondsOfDay };
  }

  // Days until the next trading day's open
  let daysAhead = 0;
  let idx = DAY_ORDER.indexOf(weekday);
  if (!WEEKEND.has(weekday) && secondsOfDay < openS) {
    daysAhead = 0;
  } else {
    do {
      daysAhead += 1;
      idx = (idx + 1) % 7;
    } while (WEEKEND.has(DAY_ORDER[idx]));
  }
  const secondsToChange = daysAhead * 86400 + openS - secondsOfDay;
  return { exchange: ex, isOpen, localTime: text, secondsToChange };
}

export function formatCountdown(totalSeconds: number, withSeconds = false): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const hh = String(h).padStart(2, "0");
  const mm = String(m).padStart(2, "0");
  const ss = String(sec).padStart(2, "0");
  if (d > 0) return `${d}d ${hh}h ${mm}m`;
  return withSeconds ? `${hh}h ${mm}m ${ss}s` : `${hh}h ${mm}m`;
}

export function formatClock(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const h = String(Math.floor(s / 3600)).padStart(2, "0");
  const m = String(Math.floor((s % 3600) / 60)).padStart(2, "0");
  const sec = String(s % 60).padStart(2, "0");
  return `${h}:${m}:${sec}`;
}
