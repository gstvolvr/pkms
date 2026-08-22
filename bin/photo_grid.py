"""Render image paths as a Markdown table so Obsidian lays them out in a grid
(images in table cells form a grid in reading view) instead of stacked."""


def grid_table(rel_paths, cols=3):
    """Return a Markdown table embedding the given vault-relative image paths."""
    if not rel_paths:
        return ""
    lines = ["|" + " |" * cols, "|" + "-|" * cols]
    for i in range(0, len(rel_paths), cols):
        chunk = rel_paths[i:i + cols]
        cells = [f"![]({p})" for p in chunk] + [""] * (cols - len(chunk))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)
