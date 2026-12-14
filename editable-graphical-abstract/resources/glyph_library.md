# Graphical-abstract glyph and legend specification

Every displayed scientific statement or object must correspond to a sourced claim or IR element. Glyphs encode supplied facts; they never fill missing facts.

## Four panels and claims

Question, methods, results, and conclusion use distinct pale panel fills plus explicit numbered titles, so meaning does not depend on color. Claims are white rounded cards with stable `data-claim-id` attributes. The claim text is copied from source material and remains real text/tspans.

## Entities, mechanisms, and steps

- Rounded blue cards represent source-named samples, biological entities, reagents, apparatus, or other resources. Type, stated quantity, and attributes remain visible.
- Green cards represent numbered method steps. Kind, milestone/output, and any termination condition remain textual.
- Directed paths represent sourced `connections`; their `from`, `to`, interface, and optional flow must agree. A separate relationship card retains the scientific label even where a path is visually simple.
- Flow cards retain ordered paths and kind. Material, energy, information, and waste styles must have matching legend entries. Arrow direction is source semantics, not a layout preference.

A typical material style is `#2171B5`, solid, destination arrow; information may use `#CB181D`, dashed, destination arrow. Activation uses an arrowhead; inhibition uses a perpendicular terminal bar (`marker: bar`), never a red/green-only distinction. Cases may use other six-digit sRGB colors, but IR, path, marker, and legend must match exactly. Bidirectional paths require source support and a double-arrow style.

## Results data

Bar and line charts encode only `data[]`. Every point has its own stable mapping-scoped key, label, numeric value, and full source reference. Values print beside points, and the chart title includes the declared unit. Validation compares values per mapping and point index, never against a global pool of numbers.

Annotations retain their display text and unit. No unit conversion or derived statistic is allowed unless explicitly sourced and represented. Uncertainty appears in a separate footer layer and blocking uncertainty prevents success.
