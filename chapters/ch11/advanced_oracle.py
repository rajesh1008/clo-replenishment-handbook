from fractions import Fraction as F

par, values, rest, debt = 10, [6, 7], 93, 90
lowest = min(values)
stacked = max(0, par - sum(par - value for value in values))
threshold = F(110, 100)
for name, adjusted, expected in [("A", lowest, True), ("B", stacked, False)]:
    ratio = F(rest + adjusted, debt)
    assert (ratio >= threshold) == expected
    print(f"Deal {name}: adjusted loan {adjusted}, coverage {float(ratio):.2%}, passes {expected}")
