import re
COMP_RE = re.compile(r'^\s*((?:real|integer|logical|character|complex|type|procedure|class)'
                     r'[^:]*?)\s*::\s*(\w+)(?:\s*\(\s*[^)]*\s*\))?(?:\s*=\s*(.*))?$', re.I)
tests = [
 "type(type_valve)     :: puff_valve",
 "type(type_puff_ctrl) :: puff_ctrl",
 "class(type_rng), dimension(:), allocatable :: rng",
 "real*8, dimension(:), allocatable :: times",
 "real*8               :: val_R, val_Z",
 "integer              :: valve_num",
]
for t in tests:
    m=COMP_RE.match(t)
    print("%-60s -> %s" % (t, (m.group(1).strip(), m.group(2)) if m else None))
