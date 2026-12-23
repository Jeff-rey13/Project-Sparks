# Sample charter-party performance clause (example)

> Example document written for the Sparks project. It is not taken from a real contract.

## Clause 29: Speed and consumption warranty

Owners warrant that the vessel, in good weather conditions, is capable of steaming fully laden at about 13.5 knots on about 30 metric tonnes of VLSFO per day, and in ballast at about 14.0 knots on about 25 metric tonnes of VLSFO per day. Auxiliary engine consumption is excluded from these figures.

## Clause 29.1: Good weather definition

Good weather means wind not exceeding Beaufort force 4 and significant wave height not exceeding 1.25 metres (Douglas sea state 3). Only days with 24 hours of continuous steaming in good weather are used to assess performance.

## Clause 29.2: Meaning of "about"

"About" allows a tolerance of 0.5 knots on speed and 5 percent on consumption. Performance is assessed against the warranted figures after applying these tolerances.

## Clause 29.3: Excluded periods

Periods of reduced speed on charterers' orders (slow or eco steaming), stoppages, drifting, engine repairs, and passages through straits, canals or traffic separation schemes are excluded from the assessment.

## Clause 29.4: Evidence and claims

Performance is assessed from the vessel's noon reports. Charterers may support a performance claim with an independent weather routing provider's analysis, which shall prevail over the vessel's reported weather where they differ. Any claim must be notified within 90 days of completion of the voyage.

```yaml
warranty:
  laden_speed_kn: 13.5
  laden_fuel_t_per_day: 30
  ballast_speed_kn: 14.0
  ballast_fuel_t_per_day: 25
  speed_tolerance_kn: 0.5
  fuel_tolerance_pct: 5
  good_weather_max_beaufort: 4
  good_weather_max_wave_height_m: 1.25
  good_weather_min_continuous_hours: 24
```
