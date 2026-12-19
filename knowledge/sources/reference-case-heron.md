# Reference case: Project Heron (fictional)

A made-up customer project (an anti-theft tracker hidden inside a bicycle frame), used as the single
worked example behind the knowledge files. Every `source: reference_case` entry in `knowledge/` must
quote a line of this file verbatim; `tests/conftest.py` checks it.

## Notes from the project file

- STM32U5 + Quectel BG95-M3
- Firmware and cloud platform stay with the customer; the factory flashes units and builds the test fixture
- FCC / CE RED / PTCRB / RoHS / UN38.3 battery transport
- IP67 minimum, IP68 preferred
- GNSS: u-blox MAX-M10S with a ceramic patch antenna
- 2000 mAh cell; at least 30 days at four fixes a day
- The carbon frame blocks RF, so the antenna window has to be agreed before the housing shape is frozen.
- Customer asked to drop industrial design and keep mechanical engineering.
- Open items: revised split quote, scope boundary, prototype-to-production timing.
- Engineering fee $21,000
- Industrial + mechanical design $11,500
- Tooling $17,000
- First offer total $49,500
- eight prototype units with CNC-machined housings
- Planning ranges only, not a commitment
- 3–5 weeks feasibility after kickoff
- 9–13 weeks first prototypes after kickoff
