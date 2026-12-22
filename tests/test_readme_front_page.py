"""Tests for the top of the README: the logo and the badges under it.

GitHub can show a page in a theme other than the browser's color scheme, so
an image picked by the color scheme can be the wrong one for the page. The
README therefore shows one logo file, and the logo paints an opaque plate of
its own behind everything it draws, so it reads the same on a light and on a
dark page.
"""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / 'README.md'
IMAGES = ROOT / '.github' / 'images'
LOGO = IMAGES / 'banner.svg'
RAW = 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/.github/images'
LOGO_BLOCK = f'<h1 align="center">\n  <img alt="Claude Code Toolbox" src="{RAW}/banner.svg" width="600">\n</h1>\n'
IMAGE_ADDRESS = re.compile(r'<img\b[^>]*\bsrc="([^"]+)"')
SCHEME_SWITCHES = ('<picture', '<source', 'prefers-color-scheme', '#gh-light-mode-only', '#gh-dark-mode-only')
SVG = '{http://www.w3.org/2000/svg}'
HEX_COLOR = re.compile(r'#[0-9A-Fa-f]{6}')


def readme() -> str:
    return README.read_text(encoding='utf-8')


def test_readme_opens_with_the_logo_block() -> None:
    assert readme().startswith(LOGO_BLOCK)


def test_readme_shows_one_logo_file_whatever_the_color_scheme() -> None:
    page = readme()

    assert IMAGE_ADDRESS.findall(page) == [f'{RAW}/{LOGO.name}']
    for switch in SCHEME_SWITCHES:
        assert switch not in page, switch


def test_readme_shows_every_file_of_the_images_directory() -> None:
    page = readme()
    names = sorted(path.name for path in IMAGES.iterdir())

    assert names == [LOGO.name]
    assert f'{RAW}/{LOGO.name}' in page


def test_readme_carries_no_deepwiki_link() -> None:
    assert 'deepwiki' not in readme().casefold()


def test_logo_paints_an_opaque_plate_of_its_own_before_anything_else() -> None:
    data = LOGO.read_bytes()
    root = ET.fromstring(data)
    _, _, width, height = root.get('viewBox', '').split()
    painted = [element for element in root.iter() if element.get('fill') is not None]

    plate = painted[0]

    assert len(painted) > 1
    assert plate.tag == f'{SVG}rect'
    assert plate in list(root)
    assert (plate.get('x'), plate.get('y'), plate.get('width'), plate.get('height')) == ('0', '0', width, height)
    assert HEX_COLOR.fullmatch(plate.get('fill', ''))
    assert not {'opacity', 'fill-opacity', 'transform', 'style'} & set(plate.keys())
    assert all(element.tag != f'{SVG}style' for element in root.iter())
    assert b'prefers-color-scheme' not in data


def relative_luminance(color: str) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    red, green, blue = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue)


def contrast_ratio(first: str, second: str) -> float:
    lighter, darker = sorted((relative_luminance(first), relative_luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def test_logo_plate_keeps_every_layer_of_the_mark_visible() -> None:
    """The lightest layer of the mark was drawn for a white page, where its contrast is 1.30.

    A plate that sits closer to that layer's own color hides it, so every color the plate
    touches keeps at least that contrast against it. The code symbol is left out: it is
    drawn on the top layer, never on the plate.
    """
    root = ET.fromstring(LOGO.read_bytes())
    code_symbol = root.find(f".//{SVG}g[@id='code-symbol']")
    assert code_symbol is not None
    on_symbol = set(code_symbol.iter())
    plate, *marks = [
        element.get('fill', '') for element in root.iter() if element.get('fill') is not None and element not in on_symbol
    ]
    colors = {color.upper() for color in marks}

    assert {'#2B2E2F', '#E5E1D8', '#C97254'} <= colors, colors
    assert all(HEX_COLOR.fullmatch(color) for color in colors), colors
    assert min(contrast_ratio(color, plate) for color in colors) >= 1.3, {
        color: round(contrast_ratio(color, plate), 2) for color in colors
    }
