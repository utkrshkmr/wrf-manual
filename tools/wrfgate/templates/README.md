# Templates

- `namelist.input`: the model settings every fire in a batch starts from. NCAR's Eaton configuration as run on CCR,
  with the fuel map read from the inputs (`fire_fuel_read = -1`). `wrf-batch` fills in the dates, run length, grid
  sizes, time step, ignition, and the output and restart intervals for each fire.
- `namelist.fire.sb40`: copied into every run as `namelist.fire`. It is WRF 4.6.0's own `test/em_fire/namelist.fire.sb40`,
  unchanged. Every value in it equals WRF's built-in default (checked against `phys/module_fr_fire_phys.F`, v4.6.0)
  except `nfuelcats = 54` instead of 53, which lets WRF accept Scott and Burgan code 204 (SB4); with the built-in 53,
  a fire whose map contains code 204 stops with "fuel category out of bounds".
