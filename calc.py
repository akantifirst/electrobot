# Common Python libraries
import os
import re
import logging
from math import sqrt, sin, acos
from export import generate_pdf

# Project modules
from cad import cad_write
from common import csv_read
from config import *


logger = logging.getLogger(__name__)

# Words that are parameters and therefore never a switchboard name
CABLE_TYPES = ('nyy', 'nym', 'nycwy', 'nhxh', 'n2xh')
MAKERS = ('abb', 'siemens', 'hager')
MEDIUMS = ('alu', 'cu')
LAYING_REFS = ('a1', 'a2', 'b1', 'b2', 'c1', 'd1', 'e1', 'f1', 'f2', 'f3', 'g1', 'g2')
MAX_SYSTEMS = 7


def clear_chars(text: str) -> float:
    """This function deletes all chars from the string,
    except digits or decimal separation dot"""
    number = 0
    try:
        number = float(''.join([e for e in text if e.isdigit() or e == '.']))
    except Exception as error:
        logger.exception(error)
    return number


def is_three_phase(voltage) -> bool:
    """Three-phase system (400 V) or single-phase system (230 V)"""
    return float(voltage) > 240


def is_parameter_word(word: str) -> bool:
    """True if the word is a known parameter (cable type, maker, conductor material, laying type)"""
    return word in CABLE_TYPES or word in MAKERS or word in MEDIUMS or word in LAYING_REFS


def parse_input(user_input):
    """
    This function parses user input and finds the values of
    electrical current, power, power factor or voltage
    """

    name = NAME
    power = POWER
    current = CURRENT
    voltage = VOLTAGE
    phi = PHI
    laying = LAYING
    cable = CABLE
    length = LENGTH
    medium = MEDIUM
    g = G
    maker = MAKER
    du_max = DU_MAX

    # Refine user input (split() also removes leading/trailing blanks, tabs and line breaks)
    user_input = user_input.replace(',', '.').lower().split()
    if not user_input:
        return None
    # get name of feeder
    first = user_input[0]
    if (sum(c.isalpha() for c in first) > 2 or first.isalpha()) and not is_parameter_word(first):
        name = first
        user_input = user_input[1:]
    try:
        for word in user_input:
            if word[len(word) - 1] == 'a':
                current = clear_chars(word)  # get current
            elif any([_ in word for _ in ['kw']]):
                power = clear_chars(word)  # get power
            elif any([_ in word for _ in CABLE_TYPES]):
                cable = str(word)  # get cable
            elif word[len(word) - 1] == 'v':
                voltage = clear_chars(word)  # get voltage
            elif word[len(word) - 1] == 'm':
                length = clear_chars(word)  # get length
            elif any([_ in word for _ in LAYING_REFS]):
                laying = str(word)  # get laying
            elif any([_ in word for _ in MEDIUMS]):
                medium = str(word)  # get medium
            elif word[len(word) - 1] == 'g':
                g = float(word[:-1])  # get g (german: gleichzeitigkeitsfaktor)
            elif any([_ in word for _ in MAKERS]):
                maker = str(word)  # get maker
            elif word[len(word) - 1] == '%':
                du_max = float(word[:-1])  # get du_max
            elif not re.search('[a-zA-Z]', word) and 0.6 <= float(word) <= 1.0:
                phi = float(word)

        # Correct user input. F1 laying type is onle for 1-pole feeders
        if voltage >= 300 and laying == 'f1':
            laying = 'f2'
        parsed_data = [name, power, current, voltage, phi, laying, cable, length, medium, g, maker, du_max]
        return parsed_data
    except ValueError:
        logger.info('Invalid user input: %s', user_input)
        return None


def power_current(power, current, voltage, phi):
    """This function calculates electrical power in kW
        or electrical current in A"""
    # Not sure if user wants power or current
    try:
        if voltage >= 300:
            power = round((sqrt(3) * phi * voltage * current) / 1000, 2)
        else:
            power = round((phi * voltage * current) / 1000, 2)
    except TypeError:
        # If this happens, {current} variable still equals whitespace and cant be divided
        # It means, that user entered power and expects current to be calculated
        if voltage >= 300:
            current = round(1000 * power / (sqrt(3) * phi * voltage), 2)
        else:
            current = round(1000 * power / (phi * voltage), 2)
    return power, current


def laying_column(laying: str, voltage) -> str:
    """Column of the ampacity table: 3 loaded conductors (three-phase) or 2 (single-phase)"""
    return laying + ('.3' if is_three_phase(voltage) else '.2')


def ampacity_table(laying: str, voltage, medium: str = MEDIUM) -> list:
    """
    Returns [(section, Iz), ...] for one cable system and the given laying type.
    Sections that are not available for this laying type (value 0 in the table) are skipped.
    The table is for copper; aluminium is approximated with AL_FACTOR.
    """
    data = csv_read(r'db/CU_Z70_U30.csv')
    column = laying_column(laying, voltage)
    if column not in data[0]:
        raise ValueError(f'Verlegeart {column.upper()} ist nicht in der Tabelle.')
    index_laying = data[0].index(column)
    factor = AL_FACTOR if medium == 'alu' else 1
    table = []
    for row in data[1:]:
        iz = float(row[index_laying])
        if iz > 0:
            table.append((float(row[0]), round(iz * factor, 1)))
    return table


def voltage_drop(voltage, length, current, phi, medium, section, system=1) -> float:
    """
    Voltage drop in % for one cable system (length in m, section in mm², current in A).
    Three-phase: factor sqrt(3), single-phase: factor 2 (outgoing and return conductor).
    """
    ro = RO_CU if medium == 'cu' else RO_AL
    k = sqrt(3) if is_three_phase(voltage) else 2
    impedance = ro * length * phi / float(section) + X * length * sin(acos(phi)) / 1000
    return 100 * k * impedance * (current / system) / voltage


def cable_section(voltage, length, current, phi, medium, laying, du_max, iz_min=None):
    """
    Finds the minimal cable section (and the number of parallel systems) that satisfies:
    - ampacity: Iz >= Ib (and Iz >= In of the protective device, if iz_min is given)
    - voltage drop: dU <= du_max
    The number of parallel systems is increased only if one system cannot satisfy both conditions.
    """
    table = ampacity_table(laying, voltage, medium)
    required = max(current, iz_min or 0)
    for system in range(1, MAX_SYSTEMS + 1):
        for section, iz in table:
            if iz < required / system:
                continue
            du = voltage_drop(voltage, length, current, phi, medium, section, system)
            if du <= du_max:
                return section, system, round(du, 2)
    logger.info('No cable section found for I=%s A, L=%s m, dU=%s %%', current, length, du_max)
    return '?', 1, '?'


def breaker_rows(maker: str) -> list:
    """Rows of the circuit breaker table of the maker: [In, type 1P (or MCCB), type 3P (or release)]"""
    return csv_read(f'db/{maker.upper()}.csv')


def breaker_rating(current, maker):
    """Rated current In of the smallest circuit breaker with In >= Ib, or None if there is none"""
    return next((float(v[0]) for v in breaker_rows(maker) if float(v[0]) >= current), None)


def circuit_breaker(current, maker, voltage):
    """
    Finds circuit breaker and tripping unit
    """
    poles = "3" if voltage > 240 or current > 63 else "1"
    data = breaker_rows(maker)

    # feeder cb (circuit breaker)
    cb = f'LS-Schalter {poles}P'
    # feeder circuit breaker type and release type
    row = next((v for v in data if float(v[0]) >= current), None)
    if row is None:
        # Current is larger than the largest circuit breaker in the table
        cb_type, release = '?', '?'
    elif float(row[0]) <= MCB_MAX:
        release = "-"
        cb_type = row[2] if poles == "3" else row[1]
    else:
        cb_type = row[1]
        release = row[2]

    # feeder ib (german: betriebsstrom)
    ib = ("Ir=" + f'{float(current):.1f}' + "A").replace('.', ',')
    return cb, cb_type, release, ib


def calc(parsed_data):
    """
    Main function that gathers all other subfunctions
    """
    name, power, current, voltage, phi, laying, cable, length, medium, g, maker, du_max = parsed_data
    # calculate power and current
    power, current = power_current(power, current, voltage, phi)
    # Miniature circuit breakers have a fixed rating: the cable must carry In (Ib <= In <= Iz).
    # Larger breakers have an adjustable release that is set to Ir = Ib.
    rating = breaker_rating(current, maker)
    iz_min = rating if rating is not None and rating <= MCB_MAX else None
    # now that we have current we can calculate the cable section
    section, system, du = cable_section(voltage, length, current, phi, medium, laying, du_max, iz_min)
    # select circuit breaker
    cb, cb_type, release, ib = circuit_breaker(current, maker, voltage)
    computed_data = [name, power, current, voltage, phi, laying,
                     cable, length, medium, g, maker, section, system, du, cb, cb_type, release, ib]
    return computed_data


def format_values(computed_data):
    """
    This function formats computed_data for export in CAD and bot answer
    """
    name, power, current, voltage, phi, laying, cable, length, medium, g, \
        maker, section, system, du, cb, cb_type, release, ib = computed_data

    poles = "5" if voltage > 240 else "3"
    ref_laying = "3" if voltage > 240 else "2"

    system = str(system) + "x" if system > 1 else ''
    name = name.upper()
    power = ("P=" + f'{float(power):.1f}' + "kW").replace('.', ',')
    g = 'g=' + str(g).replace('.', ',')
    phi = "cos(f)=" + str(phi).replace('.', ',')
    voltage = "U=" + f'{float(voltage):.0f}' + "V"
    cable = f'{cable.upper()}({medium.capitalize()})'
    section = system + (poles + "x" + format_number(section)).replace('.', ',') + "mm²"
    length = "L=" + f'{float(length):.0f}' + "m"
    du = "dU=" + (str(du).replace('.', ',')) + "%"
    laying = f'{laying.upper()}.{ref_laying}'

    formatted_data = {'name': name,
                      'power': power,
                      'g': g, 'phi': phi,
                      'voltage': voltage,
                      'cable': cable,
                      'section': section,
                      'length': length,
                      'du': du,
                      'laying': laying,
                      'cb': cb,
                      'cb_type': cb_type,
                      'release': release,
                      'ib': ib}
    return formatted_data


def format_number(value) -> str:
    """2.5 -> '2.5', 16.0 -> '16', '?' -> '?'"""
    text = str(value)
    if '.' in text:
        text = text.rstrip('0').rstrip('.')
    return text


def summary(data: dict, out_dir: str = None):
    """
    Calculates all feeders and writes the scheme as .dxf and .pdf.
    out_dir: folder for the files (one folder per request, so parallel users do not overwrite each other)
    """
    fdata, power_inp = [], 0

    project_number = data['project_number']
    project_name = data['project_name']
    switchboard = data['switchboard']

    if out_dir:
        dxf_path = os.path.join(out_dir, os.path.basename(DXF_LOCATION))
        pdf_path = os.path.join(out_dir, os.path.basename(PDF_LOCATION))
    else:
        dxf_path = os.path.join(BASE_DIR, DXF_LOCATION)
        pdf_path = os.path.join(BASE_DIR, PDF_LOCATION)

    # Perform calculations and formatting sequentially to each feeder
    for key in data:
        if "feeder" in key:
            parsed_data = parse_input(data[key])
            computed_data = calc(parsed_data)
            fdata.append(format_values(computed_data))
            power_inp += round(computed_data[1] * computed_data[9], 2)

    # Calculate cumulative power for the power input
    if len(data) < 6:
        power_inp = calc(parse_input(data['feeder1']))[1] * 1.6
    power_inp = f"{power_inp}kW e1"
    fdata.append(format_values(calc(parse_input(power_inp))))

    # Functions for generating .dxf and .pdf files
    cad_write(fdata, project_number, project_name, switchboard, dxf_path)
    generate_pdf(dxf_path, pdf_path)

    # Clear data structures for the current user request
    data.clear()
    fdata.clear()
    return dxf_path, pdf_path


def parse_project(data: str):
    project_number = "10xx"
    project_name = "Projekt Name"
    switchboard = "NSHV/GHV"
    if "," in data:
        switchboard = data.split(",", 1)[1].strip() or switchboard
        project_info = data.split(",")[0].strip()
    else:
        project_info = data.strip()
    if " " in project_info:
        if sum(_.isalpha() for _ in project_info[0]) == 0:
            project_number = project_info.split(" ")[0]
        project_name = " ".join(project_info.split(" ")[1:])
    else:
        if sum(_.isalpha() for _ in project_info) == 0:
            project_number = project_info
    return project_number, project_name, switchboard
