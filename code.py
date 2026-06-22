# code.py — Pico W watering scheduler using NTP, monotonic time, and a CSV schedule
# Requires on CIRCUITPY/lib:
#   adafruit_ntp.mpy

import os
import time
import board
import digitalio
import wifi
import socketpool
import adafruit_ntp


PUMP_PIN = board.GP15
SCHEDULE_FILE = "/schedule.csv"
SYNC_INTERVAL_S = 24 * 60 * 60
NTP_SERVER = "0.adafruit.pool.ntp.org"
LOOP_SLEEP_S = 0.2


_pump = digitalio.DigitalInOut(PUMP_PIN)
_pump.direction = digitalio.Direction.OUTPUT
_pump.value = False


def pump_on() -> None:
    _pump.value = True


def pump_off() -> None:
    _pump.value = False


def wifi_connect() -> socketpool.SocketPool:
    ssid = os.getenv("CIRCUITPY_WIFI_SSID")
    pwd = os.getenv("CIRCUITPY_WIFI_PASSWORD")
    if not ssid:
        raise RuntimeError("Missing Wi-Fi settings.toml (CIRCUITPY_WIFI_SSID/PASSWORD).")
    print("Wi-Fi: connecting to", ssid)
    wifi.radio.connect(ssid, pwd)
    print("Wi-Fi: connected, IP:", wifi.radio.ipv4_address)
    return socketpool.SocketPool(wifi.radio)


class TimeSync:
    def __init__(self, pool: socketpool.SocketPool):
        self.ntp = adafruit_ntp.NTP(pool, server=NTP_SERVER, tz_offset=0)
        self._utc_epoch = 0
        self._mono_ref = 0.0
        self._next_sync = 0.0

    def sync_now(self) -> None:
        st = self.ntp.datetime
        self._utc_epoch = int(time.mktime(st))
        self._mono_ref = time.monotonic()
        self._next_sync = self._mono_ref + SYNC_INTERVAL_S
        print(
            "NTP sync OK: %04d-%02d-%02dT%02d:%02d:%02dZ"
            % (st.tm_year, st.tm_mon, st.tm_mday, st.tm_hour, st.tm_min, st.tm_sec)
        )

    def maybe_sync(self) -> None:
        if time.monotonic() >= self._next_sync:
            try:
                self.sync_now()
            except Exception as err:
                print("NTP sync failed:", err)
                self._next_sync = time.monotonic() + 3600

    def utc_now(self) -> int:
        if self._utc_epoch == 0:
            self.sync_now()
        return int(self._utc_epoch + (time.monotonic() - self._mono_ref))


def _is_leap(year: int) -> bool:
    return (year % 4 == 0 and year % 100 != 0) or (year % 400 == 0)


def _days_in_month(year: int, month: int) -> int:
    if month == 2:
        return 29 if _is_leap(year) else 28
    return [31, -1, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]


def _weekday_sun0(year: int, month: int, day: int) -> int:
    t = [0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4]
    if month < 3:
        year -= 1
    return (year + year // 4 - year // 100 + year // 400 + t[month - 1] + day) % 7


def _last_sunday_day(year: int, month: int) -> int:
    last = _days_in_month(year, month)
    return last - _weekday_sun0(year, month, last)


def _eu_in_dst(utc_st: time.struct_time) -> bool:
    year = utc_st.tm_year
    start_day = _last_sunday_day(year, 3)
    end_day = _last_sunday_day(year, 10)
    now = (utc_st.tm_mon, utc_st.tm_mday, utc_st.tm_hour, utc_st.tm_min, utc_st.tm_sec)
    start = (3, start_day, 1, 0, 0)
    end = (10, end_day, 1, 0, 0)
    return (now >= start) and (now < end)


TZ_TABLE = {
    0: (0, None, "UTC"),
    1: (3600, "EU", "CET/CEST (Stockholm, Berlin, Paris)"),
    2: (0, "EU", "WET/WEST (Lisbon, London)"),
    3: (7200, "EU", "EET/EEST (Athens, Helsinki)"),
    4: (10800, None, "MSK (Moscow, no DST)"),
    5: (0, None, "GMT (Iceland, no DST)"),
    6: (10800, None, "TRT (Turkey, no DST)"),
}


def _get_tz_id_default() -> int:
    tz_str = os.getenv("TIMEZONE")
    if tz_str is None or tz_str.strip() == "":
        return 1
    try:
        return int(tz_str)
    except ValueError:
        return 1


def tz_label(tz_id: int) -> str:
    return TZ_TABLE.get(tz_id, TZ_TABLE[1])[2]


def utc_offset_seconds_from_utc_struct(utc_st: time.struct_time, tz_id: int) -> int:
    base_offset, dst_rule, _ = TZ_TABLE.get(tz_id, TZ_TABLE[1])
    if dst_rule == "EU" and _eu_in_dst(utc_st):
        return base_offset + 3600
    return base_offset


def parse_schedule_line(line: str, line_no: int):
    parts = [part.strip() for part in line.split(",")]
    if len(parts) != 2:
        raise ValueError("line %d: expected 2 columns" % line_no)

    hhmm = parts[0]
    duration_text = parts[1]

    time_parts = hhmm.split(":")
    if len(time_parts) != 2:
        raise ValueError("line %d: invalid time '%s'" % (line_no, hhmm))

    hour = int(time_parts[0])
    minute = int(time_parts[1])
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        raise ValueError("line %d: invalid time '%s'" % (line_no, hhmm))

    duration = int(duration_text)
    if duration <= 0:
        raise ValueError("line %d: duration must be > 0" % line_no)

    return {
        "hour": hour,
        "minute": minute,
        "duration": duration,
        "label": "%02d:%02d" % (hour, minute),
    }


def load_schedule(path: str):
    rows = []
    with open(path, "r", encoding="utf-8") as handle:
        header_seen = False
        for line_no, raw_line in enumerate(handle, 1):
            line = raw_line.strip()
            if not line:
                continue
            if not header_seen:
                header_seen = True
                if line.lower() != "time,duration":
                    raise ValueError("line 1: expected header 'time,duration'")
                continue
            rows.append(parse_schedule_line(line, line_no))

    if not rows:
        raise ValueError("schedule is empty")

    rows.sort(key=lambda row: (row["hour"], row["minute"]))
    return rows


def main():
    schedule = load_schedule(SCHEDULE_FILE)
    print("Loaded %d schedule row(s) from %s" % (len(schedule), SCHEDULE_FILE))
    for row in schedule:
        print("  %s for %ds" % (row["label"], row["duration"]))

    pool = wifi_connect()
    ts = TimeSync(pool)
    ts.sync_now()

    tz_id = _get_tz_id_default()
    zone_name = tz_label(tz_id)

    last_minute_key = None
    pump_active_until = 0.0
    last_status = 0.0

    while True:
        ts.maybe_sync()

        utc_epoch = ts.utc_now()
        utc_st = time.localtime(utc_epoch)
        offset = utc_offset_seconds_from_utc_struct(utc_st, tz_id)
        local_st = time.localtime(utc_epoch + offset)

        minute_key = (
            local_st.tm_year,
            local_st.tm_mon,
            local_st.tm_mday,
            local_st.tm_hour,
            local_st.tm_min,
        )

        if minute_key != last_minute_key:
            started = False
            now_mono = time.monotonic()
            for row in schedule:
                if row["hour"] == local_st.tm_hour and row["minute"] == local_st.tm_min:
                    end_time = now_mono + row["duration"]
                    if pump_active_until > now_mono:
                        pump_active_until = max(pump_active_until, end_time)
                    else:
                        pump_active_until = end_time
                    pump_on()
                    print(
                        "%04d-%02d-%02dT%02d:%02d:%02d (%s) | Pump ON for %ds"
                        % (
                            local_st.tm_year,
                            local_st.tm_mon,
                            local_st.tm_mday,
                            local_st.tm_hour,
                            local_st.tm_min,
                            local_st.tm_sec,
                            zone_name,
                            row["duration"],
                        )
                    )
                    started = True
            if not started:
                print(
                    "%04d-%02d-%02dT%02d:%02d:%02d (%s) | idle"
                    % (
                        local_st.tm_year,
                        local_st.tm_mon,
                        local_st.tm_mday,
                        local_st.tm_hour,
                        local_st.tm_min,
                        local_st.tm_sec,
                        zone_name,
                    )
                )
            last_minute_key = minute_key

        now_mono = time.monotonic()
        if pump_active_until and now_mono >= pump_active_until:
            pump_off()
            pump_active_until = 0.0
            print(
                "%04d-%02d-%02dT%02d:%02d:%02d (%s) | Pump OFF"
                % (
                    local_st.tm_year,
                    local_st.tm_mon,
                    local_st.tm_mday,
                    local_st.tm_hour,
                    local_st.tm_min,
                    local_st.tm_sec,
                    zone_name,
                )
            )

        if now_mono - last_status >= 30:
            status = "ON" if pump_active_until > now_mono else "OFF"
            remaining = int(pump_active_until - now_mono) if pump_active_until > now_mono else 0
            print(
                "%04d-%02d-%02dT%02d:%02d:%02d (%s) | offset:%4ds | Pump:%s | remaining:%ds"
                % (
                    local_st.tm_year,
                    local_st.tm_mon,
                    local_st.tm_mday,
                    local_st.tm_hour,
                    local_st.tm_min,
                    local_st.tm_sec,
                    zone_name,
                    offset,
                    status,
                    remaining,
                )
            )
            last_status = now_mono

        time.sleep(LOOP_SLEEP_S)


if __name__ == "__main__":
    main()
