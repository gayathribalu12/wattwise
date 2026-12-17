import math
import time

print("WATTWISE CPU workload started", flush=True)

while True:
    sum(math.sqrt(i) for i in range(1_000_000))
