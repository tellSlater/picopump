# Picopump — Pico W (CircuitPython)

**What it is (short):** A Raspberry Pi Pico W script that drives a 5 V water pump on a daily schedule.
The schedule is stored in a simple CSV file with two columns: `time` and `duration`.

---

## Code description
- Main file: **`code.py`** (CircuitPython).
- Schedule file: **`schedule.csv`** in the CIRCUITPY root.
- **Timekeeping:** Daily NTP sync; between syncs it advances using `time.monotonic()` so there is no sleep drift.
- **Local time:** Lightweight EU DST handling (last Sun of Mar/Oct). A `TIMEZONE` env var is read as a timezone index.
- **Pump control:** One digital output on **GP15** drives a logic-level MOSFET such as **IRLZ44N**.
- **Scheduling:** Each CSV row defines a time of day like `13:30` and a pump duration in seconds.
- **Resilience:** If Wi-Fi/NTP is unavailable after startup, it keeps running on the monotonic clock and retries syncing later.

### Requirements
- CircuitPython for Pico W (10.x recommended).
- `CIRCUITPY/lib/adafruit_ntp.mpy` present on the device.

### Configure
Create `settings.toml` on the CIRCUITPY drive:
```toml
CIRCUITPY_WIFI_SSID = "your-ssid"
CIRCUITPY_WIFI_PASSWORD = "your-password"
TIMEZONE = 1   # 1 = Europe/Stockholm, Berlin, Paris
```

Copy **`code.py`** and **`schedule.csv`** to the CIRCUITPY root and reset the board.

### Schedule format
The CSV file must have this header:

```csv
time,duration
13:30,8
20:15,5
```

- `time` is local time in 24-hour `HH:MM` format.
- `duration` is pump run time in seconds.

---

## Hardware (very brief)
Use a **logic-level MOSFET** between the Pico and the pump, for example an **IRLZ44N**.
The code expects the MOSFET gate on **GP15** and switches it fully on or off.

Basic wiring:
- **GP15** -> gate resistor -> MOSFET gate
- MOSFET source -> GND
- MOSFET drain -> pump negative
- Pump positive -> +5 V
- Flyback diode across the pump
- Common ground between Pico and the 5 V pump supply

If you power the Pico from an external 5 V source while also programming over USB, avoid unintended back-feeding into the rest of the hardware.

---

## Files
- [code.py](/home/ilias/Repos/picopump/code.py)
- [schedule.csv](/home/ilias/Repos/picopump/schedule.csv)

## License
Add your preferred license file if you want to publish or reuse the project more formally.
