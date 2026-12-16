-- Portable unoccupied test: Haystack occupancy_status text tokens and 0-1 fraction bindings.
(
              LOWER(trim(CAST(h.occupancy_status AS VARCHAR))) IN
                ('unoccupied','unocc','off','false','night','standby','setback','no')
              OR (
                fdd.try_double(trim(CAST(h.occupancy_status AS VARCHAR))) IS NOT NULL
                AND fdd.try_double(trim(CAST(h.occupancy_status AS VARCHAR))) <= 0.05
              )
            )
