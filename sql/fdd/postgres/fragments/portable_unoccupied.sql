(
              LOWER(trim(CAST(h.occupancy_status AS VARCHAR))) IN
                ('unoccupied','unocc','off','false','night','standby','setback','no')
              OR (
                fdd.try_double(trim(CAST(h.occupancy_status AS VARCHAR))) IS NOT NULL
                AND fdd.try_double(trim(CAST(h.occupancy_status AS VARCHAR))) <= 0.05
              )
            )