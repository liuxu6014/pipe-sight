"""把引用清单收敛到正文实际使用的来源，保证「N 条引用」与正文一致。"""

from __future__ import annotations

import re

_REFERENCE_TITLES = ('参考资料', '参考文献', 'references')
_MARKER = re.compile(r'\[(\d+)\]')
_REF_LINE = re.compile(r'^\[(\d+)\]\s*(.+)$')


def _is_reference_title(title) -> bool:
    return str(title or '').strip().lower() in _REFERENCE_TITLES


def _split_references(content: str) -> tuple[str, list[str] | None, str]:
    """返回（正文, 参考资料行列表或无参考资料段落, 原参考资料标题）。"""
    match = re.search(r'^\s*\*\*(参考资料|参考文献|references)\*\*\s*$', content, re.M | re.I)
    if not match:
        return content, None, '参考资料'
    body = content[: match.start()].rstrip()
    tail = content[match.end():].strip('\n')
    lines = [line.strip() for line in tail.split('\n') if line.strip()]
    return body, lines, match.group(1)


def reconcile_citations(content: str, sections: list[dict], materials: list[dict]) -> tuple[str, list[dict], list[dict]]:
    """仅保留正文实际引用的来源，并重新编号正文、参考资料与选材清单。

    参考资料不存在或正文未引用任何来源时原样返回，避免破坏简报复筛等结构。
    """
    if not content or not materials:
        return content, sections, materials
    body, reference_lines, reference_title = _split_references(content)
    if reference_lines is None and not _MARKER.search(body):
        return content, sections, materials
    used = sorted({int(value) for value in _MARKER.findall(body) if 1 <= int(value) <= len(materials)})
    if not used:
        return content, sections, materials
    if len(used) == len(materials):
        return content, sections, materials

    mapping = {old: new for new, old in enumerate(used, 1)}

    def renumber(text: str) -> str:
        return _MARKER.sub(lambda m: f'[{mapping.get(int(m.group(1)), m.group(1))}]', text)

    new_body = renumber(body)
    new_materials = [materials[old - 1] for old in used]

    new_references = None
    if reference_lines is not None:
        filtered = []
        for line in reference_lines:
            line_match = _REF_LINE.match(line)
            if not line_match:
                continue
            old = int(line_match.group(1))
            if old in mapping:
                filtered.append(f'[{mapping[old]}] {line_match.group(2)}')
        new_references = filtered

    new_sections = []
    for section in sections or []:
        if _is_reference_title(section.get('title')):
            if new_references is not None:
                new_sections.append({**section, 'content': '\n'.join(new_references)})
            else:
                new_sections.append(section)
            continue
        new_sections.append({**section, 'content': renumber(str(section.get('content') or ''))})

    new_content = new_body
    if new_references:
        new_content = new_body.rstrip() + f'\n\n**{reference_title}**\n\n' + '\n\n'.join(new_references)
    return new_content, new_sections, new_materials
