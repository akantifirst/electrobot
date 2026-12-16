"""
Reverse calculation: from a given cable section to the protective device,
the current-carrying capacity and the maximum cable length.

Input examples (one line, like the quick calculation):
    "5x16mm2"                -> 400 V, 1 system, laying and other parameters from defaults
    "3x2,5 b2 230v"          -> 230 V (2 loaded conductors), laying B2
    "16mm² e1 45m"           -> voltage drop at 45 m is shown as well
    "2x5x240 f2 abb 1%"      -> 2 parallel systems, dU max 1 %
    "5x10 20a"               -> load given: max. length for Ib = 20 A, check Ib <= In <= Iz

Rules:
    Iz   = ampacity from db/CU_Z70_U30.csv (one system) x number of systems (Al: x AL_FACTOR)
    In   = largest circuit breaker of the maker with In <= Iz  (overload protection Ib <= In <= Iz)
    Pmax = sqrt(3) * U * In * cos(phi) (three-phase) or U * In * cos(phi) (single-phase)
    Lmax (voltage drop)  = length at which dU = dU max for I = Ib (if given) else I = In
    Lmax (disconnection) = only miniature circuit breakers (B characteristic, Ia = 5 x In):
                           C_MIN * U0 / (Ia * 2 * ro / (S * n)); PE = phase conductor,
                           without the impedance of the upstream network (upper limit)
"""
import re
from math import sqrt, sin, acos

from config import (
    VOLTAGE,
    MCB_MAX,
    MCB_TRIP_FACTOR,
    U0,
    C_MIN,
    X,
    RO_CU,
    RO_AL,
    AL_FACTOR)
from calc import (
    parse_input,
    power_current,
    is_three_phase,
    ampacity_table,
    laying_column,
    voltage_drop,
    breaker_rows,
    format_number)


# "16mm2", "16mm²", "16qmm", "16mm", "5x16", "5x16mm2", "2x5x240", "3x2.5mm²"
SECTION_PATTERN = re.compile(
    r'^(?:(?P<systems>\d+)x)??(?:(?P<cores>\d+)x)?(?P<section>\d+(?:\.\d+)?)(?P<unit>mm2|mm²|mm|qmm)?$')


def _normalize(message_text: str) -> str:
    text = message_text.replace(',', '.').replace('×', 'x').lower()
    # "16 mm²" -> "16mm²", "5 x 16" -> "5x16"
    text = re.sub(r'(\d)\s+(mm2|mm²|mm|qmm)(?=\s|$)', r'\1\2', text)
    text = re.sub(r'(\d)\s*x\s*(?=\d)', r'\1x', text)
    return text


def _match_section(word: str):
    match = SECTION_PATTERN.match(word)
    if not match:
        return None
    # A plain number is no section: either the unit or a "cores x" prefix is required
    if not match.group('unit') and not match.group('cores'):
        return None
    return match


def section_provided(message_text) -> bool:
    """True if the message contains a cable section like '5x16', '16mm2' or '2x5x240'"""
    if not message_text:
        return False
    return any(_match_section(word) for word in _normalize(message_text).split())


def parse_reverse(message_text: str):
    """
    Returns a dict with the parameters of the reverse calculation, or None if no section was found.
    All parameters except the section are parsed like in the quick calculation (calc.parse_input).
    """
    words = _normalize(message_text).split()
    section_match, rest = None, []
    for word in words:
        match = _match_section(word) if section_match is None else None
        if match:
            section_match = match
        else:
            rest.append(word)
    if section_match is None:
        return None

    section = float(section_match.group('section'))
    cores = int(section_match.group('cores')) if section_match.group('cores') else None
    systems = int(section_match.group('systems')) if section_match.group('systems') else 1
    if section <= 0 or systems < 1:
        return None

    voltage_given = any(re.fullmatch(r'\d+(\.\d+)?v', word) for word in rest)
    length_given = any(re.fullmatch(r'\d+(\.\d+)?m', word) for word in rest)
    # Cable with 2 or 3 cores (L, N, PE) -> single-phase circuit, if the voltage is not given
    if not voltage_given and cores in (2, 3):
        rest.append('230v')

    parsed = parse_input(' '.join(rest)) if rest else parse_input(f'{VOLTAGE}v')
    if parsed is None:
        return None
    name, power, current, voltage, phi, laying, cable, length, medium, g, maker, du_max = parsed

    load_given = power != ' ' or current != ' '
    if load_given:
        power, current = power_current(power, current, voltage, phi)
    else:
        power, current = None, None

    return {'name': name, 'section': section, 'cores': cores, 'systems': systems,
            'voltage': voltage, 'phi': phi, 'laying': laying, 'cable': cable,
            'length': length if length_given else None, 'medium': medium, 'maker': maker,
            'du_max': du_max, 'current': current, 'power': power}


def max_length_voltage_drop(voltage, current, phi, medium, section, systems, du_max) -> float:
    """Length in m at which the voltage drop reaches du_max (inverse of calc.voltage_drop)"""
    ro = RO_CU if medium == 'cu' else RO_AL
    k = sqrt(3) if is_three_phase(voltage) else 2
    impedance_per_m = ro * phi / section + X * sin(acos(phi)) / 1000
    return du_max * voltage / (100 * k * (current / systems) * impedance_per_m)


def max_length_disconnection(rating, medium, section, systems) -> float:
    """
    Maximum length for automatic disconnection (TN system, fault L-PE) of a miniature circuit breaker
    with B characteristic. PE conductor = phase conductor, upstream network impedance neglected.
    """
    ro = RO_CU if medium == 'cu' else RO_AL
    trip_current = MCB_TRIP_FACTOR * rating
    loop_resistance_per_m = 2 * ro / (section * systems)
    return C_MIN * U0 / (trip_current * loop_resistance_per_m)


def _device(row, three_phase):
    """Poles, type and release of a row of the circuit breaker table (like calc.circuit_breaker)"""
    rating = float(row[0])
    poles = '3' if three_phase or rating > MCB_MAX else '1'
    if rating <= MCB_MAX:
        return poles, (row[2] if poles == '3' else row[1]), '-'
    return poles, row[1], row[2]


def reverse_calc(data: dict) -> dict:
    """
    Calculates protective device, ampacity and maximum length for the given cable.
    Raises ValueError with a message for the user if the section cannot be calculated.
    """
    section, systems = data['section'], data['systems']
    voltage, laying, medium = data['voltage'], data['laying'], data['medium']
    three_phase = is_three_phase(voltage)

    table = dict(ampacity_table(laying, voltage, medium))
    if section not in table:
        available = '; '.join(format_number(s).replace('.', ',') for s in table)
        raise ValueError(f'Für Verlegeart {laying_column(laying, voltage).upper()} ist der Querschnitt '
                         f'{format_number(section)}mm² nicht in der Tabelle.\n'
                         f'Verfügbar: {available} mm²')
    iz = round(table[section] * systems, 1)

    rows = breaker_rows(data['maker'])
    # Largest circuit breaker with In <= Iz (overload protection In <= Iz)
    max_row = None
    for candidate in rows:
        if float(candidate[0]) <= iz:
            max_row = candidate
    if max_row is None:
        raise ValueError(f'Kein Schutzorgan mit In ≤ Iz={format_number(iz)}A in der Tabelle '
                         f'{data["maker"].upper()} vorhanden.')
    rating_max = float(max_row[0])
    # Miniature circuit breakers have a fixed rating (I max = In); larger breakers have an
    # adjustable release that can be set up to Ir = Iz (like the quick calculation sets Ir = Ib)
    i_max = rating_max if rating_max <= MCB_MAX else iz

    # Protective device for the load (if given): smallest breaker with In >= Ib, like the quick calculation
    load = data['current']
    row, load_ok = max_row, True
    if load is not None:
        load_row = next((v for v in rows if float(v[0]) >= load), None)
        load_ok = load_row is not None and load <= i_max and (float(load_row[0]) <= iz or float(load_row[0]) > MCB_MAX)
        if load_ok:
            row = load_row
    rating = float(row[0])
    mcb = rating <= MCB_MAX
    poles, cb_type, release = _device(row, three_phase)
    max_cb_type = _device(max_row, three_phase)[1]

    phi = data['phi']
    p_max = (sqrt(3) if three_phase else 1) * voltage * i_max * phi / 1000

    # Current for the voltage drop: load current if given, otherwise the maximum current
    current = load if load is not None else i_max
    l_du = max_length_voltage_drop(voltage, current, phi, medium, section, systems, data['du_max'])
    l_off = max_length_disconnection(rating, medium, section, systems) if mcb else None
    l_max = min(l_du, l_off) if l_off is not None else l_du

    du_at_length = None
    if data['length'] is not None:
        du_at_length = round(voltage_drop(voltage, data['length'], current, phi, medium, section, systems), 2)

    return {'iz': iz, 'rating': rating, 'rating_max': rating_max, 'max_cb_type': max_cb_type,
            'i_max': i_max, 'mcb': mcb,
            'poles': poles, 'cb_type': cb_type, 'release': release, 'p_max': p_max, 'current': current,
            'l_du': l_du, 'l_off': l_off, 'l_max': l_max, 'du_at_length': du_at_length,
            'three_phase': three_phase, 'load_ok': load_ok}


def _num(value, digits=1) -> str:
    return f'{value:.{digits}f}'.replace('.', ',')


def _percent(value) -> str:
    return format_number(value).replace('.', ',') + '%'


def format_reverse(data: dict, result: dict) -> str:
    """Answer text of the bot (HTML, monospace block like the quick calculation)"""
    cores = data['cores'] or (5 if result['three_phase'] else 3)
    systems = f"{data['systems']}x" if data['systems'] > 1 else ''
    section = f"{systems}{cores}x{format_number(data['section'])}".replace('.', ',') + 'mm²'
    laying = f"{data['laying'].upper()}.{'3' if result['three_phase'] else '2'}"
    load = data['current']
    if load is not None:
        current_text = f"Ib={_num(load)}A"
    elif result['i_max'] == result['rating_max']:
        current_text = f"In={_num(result['i_max'], 0)}A"
    else:
        current_text = f"Ir={_num(result['i_max'])}A"
    rating_text = f"In={_num(result['rating'], 0)}A"
    if not result['mcb']:
        rating_text += f", Ir ≤ {_num(result['iz'])}A"

    lines = [
        f"Kabel:          {data['cable'].upper()}({data['medium'].capitalize()}) {section}",
        f"Verlegeart:     {laying}",
        f"Spannung:       U={data['voltage']:.0f}V",
        f"Belastbarkeit:  Iz={_num(result['iz'])}A",
        f"Schutzorgan:    LS-Schalter {result['poles']}P",
        f"S.-organ Typ:   {result['cb_type']}",
        f"Auslöser:       {result['release']}",
        f"Nennstrom:      {rating_text}",
    ]
    if load is not None and result['rating'] != result['rating_max']:
        lines.append(f"Schutz max:     In={_num(result['rating_max'], 0)}A ({result['max_cb_type']})")
    lines += [
        f"Strom max:      I={_num(result['i_max'])}A",
        f"Leistung max:   P={_num(result['p_max'])}kW (cos(f)={str(data['phi']).replace('.', ',')})",
        f"L max (dU):     {result['l_du']:.0f}m (dU={_percent(data['du_max'])}, {current_text})",
    ]
    if result['l_off'] is not None:
        lines.append(f"L max (Absch.): {result['l_off']:.0f}m (B{result['rating']:.0f}, "
                     f"Ia={MCB_TRIP_FACTOR * result['rating']:.0f}A)")
    lines.append(f"L max:          {result['l_max']:.0f}m")
    if result['du_at_length'] is not None:
        lines.append(f"Spannungsfall:  dU={_num(result['du_at_length'], 2)}% bei L={data['length']:.0f}m")

    notes = []
    if load is not None:
        if result['load_ok']:
            notes.append(f"Ib={_num(load)}A ≤ In={_num(result['rating'], 0)}A ≤ Iz={_num(result['iz'])}A: "
                         f"Überlastschutz erfüllt." if result['mcb'] else
                         f"Ib={_num(load)}A ≤ Ir ≤ Iz={_num(result['iz'])}A: Überlastschutz erfüllt "
                         f"(Auslöser auf Ir={_num(load)}A einstellen).")
        else:
            notes.append(f"<b>Achtung:</b> Ib={_num(load)}A – kein Schutzorgan mit Ib ≤ In ≤ Iz={_num(result['iz'])}A. "
                         f"Der Querschnitt reicht für diese Last nicht aus. Angegeben ist das größte zulässige "
                         f"Schutzorgan, die Längen gelten für Ib.")
    if result['du_at_length'] is not None and result['du_at_length'] > data['du_max']:
        notes.append(f"<b>Achtung:</b> dU bei {data['length']:.0f}m überschreitet {_percent(data['du_max'])}.")
    if result['l_off'] is not None:
        notes.append('Abschaltbedingung: TN-System, B-Charakteristik, PE = Außenleiterquerschnitt, '
                     'ohne Vorimpedanz des Netzes (Obergrenze, mit Zs prüfen).')
    else:
        notes.append('Abschaltbedingung abhängig von der Einstellung des Auslösers (Ii) – separat prüfen.')
    if data['systems'] > 1:
        notes.append('Parallele Systeme: Häufungsfaktoren sind nicht berücksichtigt.')
    if data['medium'] == 'alu':
        notes.append(f'Aluminium: Belastbarkeit genähert mit Faktor {str(AL_FACTOR).replace(".", ",")} zu Cu.')

    return '<code>' + '\n'.join(lines) + '</code>\n\n' + '\n'.join(notes)
