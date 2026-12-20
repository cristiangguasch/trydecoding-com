"""Decoding's colours, shared by every dashboard tab. The website uses the same values (website/static/style.css) and
explains them on trydecoding.com/brand. Streamlit's own widgets take theirs from .streamlit/config.toml.

Black, white and green-tinted greys do most of the work. Green marks you and what's going well; pink marks what isn't
(green against red is the pair colour-blind readers confuse most; green against pink stays apart)."""

# What a colour means, wherever it appears.
OWN = GOOD = "#009735"      # you, positive, correct
BAD = "#ac0eb2"             # negative, incorrect
WARN = "#f0960f"            # outdated, partial
ORANGE = "#d5500b"          # a second version of the same measure
VIOLET = "#a159e8"          # your annotations, visibility
GREY = "#8b9687"            # other brands, missing data
GREY_LIGHT = "#c7d4c4"      # background bars next to yours
SOFT = "#575d56"            # quiet text

# Chart series, in fixed order, never cycled. Checked for colour-blind separation between neighbours. The seventh is
# under 3:1 on white, so charts using it keep their labels and tooltips.
CATEGORICAL = ["#009735", "#a159e8", "#d5500b", "#3d9cf0", "#7d8f2a", "#0065ad", "#f0960f", "#ac0eb2"]
SEQUENTIAL = ["#f1f5f0", "#d7face", "#9df0a8", "#19e76e", "#0fbf54", "#009735", "#00702a"]  # small to large

# Tier ladder: green is good and deepens with the recommendation, grey is the neutral middle, pink is a warning.
TIER_COLORS = {"championed": "#009735", "shortlisted": "#19e76e", "neutral": "#a2ae9d", "mixed": "#ffa9fd",
               "discouraged": "#ac0eb2", "not_mentioned": "#e3eae1", "unscored": "#f1f5f0"}
# Tiles behind the initials of brands with no favicon.
AVATAR = ["#000000", "#323432", "#575d56", "#213026", "#302130", "#212a30"]
