// A small colour key for the code panels on Results. Red marks the checked
// lines that break a rule, green only a correct example from the project,
// and a neutral "+" a line the diff adds.
export default function CodeLegend({ project, diff = false }) {
  return (
    <ul className="legend" aria-label="Colour key">
      <li>
        <i className="legend__swatch legend__swatch--violation" aria-hidden="true" />
        Your lines that break the rule
      </li>
      <li>
        <i className="legend__swatch legend__swatch--cited" aria-hidden="true" />
        Correct example from {project}
      </li>
      {diff && (
        <li>
          <i className="legend__swatch legend__swatch--added" aria-hidden="true">
            +
          </i>
          Line added by the diff
        </li>
      )}
    </ul>
  );
}
