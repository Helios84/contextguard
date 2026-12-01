// A repository path with its lines. When config.json names a github.com
// repository, the path links to the file at the pinned commit; the app itself
// never requests that page, it is only a link the user can click. "Copy path"
// copies the plain path.
import { useAppState } from '../state/AppState.jsx';
import { pathLines } from '../utils/format.js';
import { githubUrl } from '../utils/links.js';

export default function RepoPath({ repoUrl, commit, path, start, end }) {
  const { notify } = useAppState();
  const href = githubUrl(repoUrl, commit, path, start, end);
  const text = pathLines(path, start, end);

  async function copy() {
    try {
      await navigator.clipboard.writeText(path);
      notify(`Copied ${path}`);
    } catch {
      notify(`Copying is not available here. The path is ${path}`);
    }
  }

  return (
    <span className="repo-path">
      {href ? (
        <a
          className="repo-path__text repo-path__link"
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          title="Open this file at the pinned commit on GitHub"
        >
          {text}
        </a>
      ) : (
        <span className="repo-path__text">{text}</span>
      )}
      <button type="button" className="button button--text repo-path__copy" onClick={copy} aria-label={`Copy path ${path}`}>
        Copy path
      </button>
    </span>
  );
}
