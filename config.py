import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_token() -> str:
    """
    The bot token is never stored in the repository.
    It is read from the environment variable ELECTROBOT_TOKEN
    or from the file token.txt next to this file (ignored by git).
    """
    token = os.environ.get('ELECTROBOT_TOKEN', '').strip()
    if token:
        return token
    try:
        with open(os.path.join(BASE_DIR, 'token.txt'), encoding='utf-8') as token_file:
            return token_file.read().strip()
    except OSError:
        return ''


TOKEN = _load_token()

NAME = "uv-av-xx"
POWER = " "
CURRENT = " "
VOLTAGE = 400
PHI = 0.95
LAYING = "e1"
CABLE = "nyy"
LENGTH = 30
MEDIUM = "cu"
G = 0.7
MAKER = "abb"
DU_MAX = 1.5

X = 0.08
RO_CU = 0.0225
RO_AL = 0.036
# Current-carrying capacity of aluminium conductors relative to copper (approximation, DIN VDE 0298-4)
AL_FACTOR = 0.78
# Largest rated current of miniature circuit breakers (fixed rating, B characteristic)
MCB_MAX = 63
# Tripping current of B characteristic: Ia = 5 x In
MCB_TRIP_FACTOR = 5
# Nominal line-to-earth voltage and voltage factor cmin for the minimal short-circuit current
U0 = 230
C_MIN = 0.95
LAYING_TYPES = " a1| a2| b1| b2| c1| d1| e1| f1| f2| f3| g1| g2"
PDF_LOCATION = "output/export.pdf"
DXF_LOCATION = "output/template.dxf"
BGCOLOR = '#FFFFFF'
