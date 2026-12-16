# Common python libraries
import asyncio
import logging
import os
import tempfile

# Frameworks
from aiogram import (
    Bot,
    Dispatcher,
    F)
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import (
    State,
    StatesGroup)
from aiogram.types import (
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    FSInputFile)

# Project files
from config import (
    TOKEN,
    BASE_DIR,
    LAYING_TYPES,
    LAYING)
from common import (
    keyboard_laying,
    laying_provided,
    load_provided,
    get_name,
    csv_read)
from calc import (
    parse_input,
    calc,
    format_values,
    parse_project,
    summary)
from reverse import (
    section_provided,
    parse_reverse,
    reverse_calc,
    format_reverse)


logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
logger = logging.getLogger('electrobot')
OUTPUT_DIR = os.path.join(BASE_DIR, 'output')
os.makedirs(OUTPUT_DIR, exist_ok=True)

dispatcher = Dispatcher()
laying_types = LAYING_TYPES
laying = LAYING


# TODO:
#  check if it is possible to calculate without tables
#  move from csv files to redis database
#  add "options" section
#  add "verlegearten"
#  add possibility expand frame based on number of feeders
#  solve text scaling problem with Matplotlib backend
#  add generation of a report in Excel with xlwings
#  add generation of a report in pdf

# States for Finite State Machine
class Form(StatesGroup):
    feeder = State()
    laying = State()
    project = State()


@dispatcher.message(F.text.casefold().in_({'/abbr', 'abbr', 'abbruch'}))
async def process_cancel(message: Message, state: FSMContext) -> None:
    if await state.get_state() is not None:
        await state.clear()
        await message.answer("Vorgang ist vom Benutzer abgebrochen", reply_markup=ReplyKeyboardRemove())


@dispatcher.message(F.text.casefold().in_({'/start', '/hilfe', 'start', 'hilfe'}))
async def process_help(message: Message, state: FSMContext):
    await state.clear()
    await message.answer('<b>Willkomen zu Electrobot</b>.\n\n'
                         'Dieses Program ist geeignet um schnell den Kabelquerschnitt, den Spannungsfall, '
                         'oder den LS-Schalter sowie andere Parameter für ein oder auch für mehrere '
                         'Stromkreise zu ermitteln. Das Programm hat 3 Modi:\n',
                         reply_markup=ReplyKeyboardRemove(),
                         parse_mode='HTML')

    await message.answer('<b>Modus 1. Schnelle Kalkulation</b>\n\n'
                         'Schnelle Kalkulation eines Spannungsabgangs mit Ergebniss im Textform. '
                         'Tragen Sie bitte einfach die Nennleistung oder den Nennstrom ein. '
                         'Groß- und Kleinschreibung spielen hier keine Rolle.\n\n'
                         'Beispiel: <i>"23kw"</i> <b>oder</b> <i>"45a"</i>\n\n'
                         'Zusätzlich kann man andere Parameter, wie z.B. Kabellänge, '
                         'Verlegeart, oder zulässiger Spannungsfall, definieren.\n\n'
                         'Еine vollständige Liste der möglichen Optionen ist per Befehl /param verfügbar. '
                         'Wenn die in der Benutzereingabe fehlen, werden in der Berechnung '
                         'die Ursprungsparameter (siehe /opt) benutzt.\n',
                         reply_markup=ReplyKeyboardRemove(),
                         parse_mode='HTML')

    await message.answer('<b>Modus 2. Hauptverteilerberechnung</b>\n\n'
                         'Hauptverteilerberechnung (mehrere Spannungsabgänge) mit Ergebnis im Form eines '
                         'Schemas im <b>CAD</b> Dateiformat.\n\n'
                         'Um zu diesen Modi zu wechseln, muss der Befehl <b>"/hv"</b> eingegeben werden. '
                         'In diesem Modi ist die sequentielle Eingabe von mehreren Stromkreisen möglich. '
                         'Die Parameter jedes Stromkreises werden in einzeilige Eingabe angegeben, wie '
                         'auch im Modi 1.\n\n'
                         'Nach Eingabe der Parameter des Stromkreises wird der Benutzer aufgefordert, einen '
                         'anderen Stromkreis einzugeben oder die Berechnung abzuschliessen. Nachdem alle '
                         'Stromkreise eingegeben sind, muss der Nummer und der Name des Projekts eingegeben '
                         'werden.\n\n'
                         'Im Schluss bekommt man die Berechnung im Form eines Schemata sowie eine tabellarische '
                         'Auflistung aller Stromkreise.',
                         reply_markup=ReplyKeyboardRemove(),
                         parse_mode='HTML')

    await message.answer(HELP_REVERSE, reply_markup=ReplyKeyboardRemove(), parse_mode='HTML')


HELP_REVERSE = ('<b>Modus 3. Rückrechnung aus dem Kabelquerschnitt</b>\n\n'
                'Geben Sie den Querschnitt ein (statt Leistung oder Strom). Der Bot ermittelt '
                'die Belastbarkeit Iz, das größte zulässige Schutzorgan (In ≤ Iz), die maximale '
                'Leistung und die maximale Kabellänge (Spannungsfall und Abschaltbedingung).\n\n'
                'Beispiele: <i>"5x16mm2"</i>, <i>"3x2,5 b2"</i>, <i>"16mm² e1 45m"</i>, '
                '<i>"2x5x240 f2 1%"</i>, <i>"5x10 20a"</i>\n\n'
                '3x… oder 2x… = 230V, sonst 400V (oder Spannung angeben, z.B. 230v). '
                '"2x5x240" = 2 parallele Kabel 5x240mm². Mit Strom/Leistung (z.B. 20a, 11kw) wird '
                'Ib ≤ In ≤ Iz geprüft und die Länge für Ib berechnet. Weitere Parameter wie im Modus 1 '
                '(siehe /param).')


@dispatcher.message(F.text.casefold().in_({'/param', 'param'}))
async def process_param(message: Message, state: FSMContext):
    await state.clear()
    await message.answer('<b>Stromkreis Parameter</b>\n\n'
                         'Die folgende Stromkreisparameter kann man '
                         '(mit Leerzeichen getrennt) optional eingeben:\n\n'
                         '<b>Unterverteiler Name:</b>\n\n'
                         'Beliebige Name. Wenn vorhanden, muss ohne Leerzeichen als erstes Wort im\n '
                         'Eingabe angegeben werden.\n'
                         '<i>Beispiel: <b>uv-av-01</b></i>\n\n'
                         '<b>Kabeltyp:</b>\n\n'
                         'Folgende Kabeltypen werden derzeit unterstützt: NYY, NYCWY, NYM, NHXH.\n'
                         '<i>Beispiel: nycwy</i>\n\n'
                         '<b>Spannung des Stromkreises:</b>\n\n'
                         'Eine Zahl mit dem Suffix "v"\n'
                         '<i>Beispiel: 400v, 415v, 230v, 220v</i>\n\n'
                         '<b>Kabellänge des Stromkreises:</b>\n\n'
                         'Eine Zahl mit dem Suffix "m"\n'
                         '<i>Beispiel: 30m, 156m, 10m, 50m</i>\n\n'
                         '<b>Verlegeart des Kabels:</b>\n\n'
                         'Verlegearten siehe /verl\n'
                         'A1, A2, B1, B2, C1, E1 usw.\n'
                         '<i>Beispiel: a1, a2, c1, f1, f2</i>\n\n'
                         '<b>Leitermaterial:</b>\n\n'
                         'Folgende Leitermateriale werden \nderzeit unterstützt: Cu, Alu. \n'
                         '<i>Beispiel: cu, alu</i>\n\n'
                         '<b>Hersteller des Schutzorgans:</b>\n\n'
                         'Folgende Hersteller werden \nunterstützt: '
                         'ABB, Siemens, Hager\n'
                         '<i>Beispiel: abb, siemens, hager</i>\n\n'
                         '<b>Zulässiger Spannungsfall:</b>\n\n'
                         'Eine Zahl mit dem Suffix "%"\n'
                         '<i>Beispiel: 4%, 2.5%, 0.5%</i>\n\n'
                         '<b>Leistungsfaktor cos(f):</b>\n\n'
                         'Eine Zahl von 0,5 bis 1,0 ohne Suffix\n'
                         '<i>Beispiel: 0.76, 0.98, 0.95</i>\n\n'
                         '<b>Gleichzeitigkeitsfaktor:</b>\n\n'
                         'eine Zahl mit dem Suffix "g"\n'
                         '<i>Beispiel: <b>0.65g, 0.4g</b></i>\n\n'

                         'Alle Parameter, ausser Nennstrom oder Nennleistung, sind optional. '
                         'Wenn die in Benutzereingabe fehlen, werden für die Berechnung '
                         'die Ursprungparameter benutzt. '
                         'Die Optionen siehe unter /opt',
                         reply_markup=ReplyKeyboardRemove(),
                         parse_mode='HTML')


@dispatcher.message(F.text.casefold().in_({'/quer', 'quer', '/querschnitt', 'querschnitt'}))
async def process_reverse_help(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(HELP_REVERSE, reply_markup=ReplyKeyboardRemove(), parse_mode='HTML')


@dispatcher.message(F.text.casefold().in_({'/verl', 'verl'}))
async def process_laying_types(message: Message, state: FSMContext):
    await state.clear()
    rows = csv_read(r'db/LAYING.csv')
    await message.answer('<b>Verlegearten</b>\n\n' + '\n'.join(f'{row[0].upper()}: {row[1]}' for row in rows),
                         reply_markup=ReplyKeyboardRemove(),
                         parse_mode='HTML')


@dispatcher.message(F.text.casefold().in_({'/opt', 'opt'}))
async def process_options(message: Message, state: FSMContext):
    await state.clear()
    await message.answer('Diese Sektion ist derzeit in Bearbeitung ',
                         reply_markup=ReplyKeyboardRemove(),
                         parse_mode='HTML')


@dispatcher.message(Form.feeder, F.text.casefold() == "fertig")
async def process_project(message: Message, state: FSMContext) -> None:
    await state.set_state(Form.project)
    await message.answer("Geben Sie bitte die Projektnummer und den Namen ein.\n"
                         "Optional geben Sie die UV-Name mit Komma getrennt ein.\n"
                         "<i>Beispiel: 1025 Philharmonie Gasteig, NSHV-BK1</i>",
                         reply_markup=ReplyKeyboardRemove())


@dispatcher.message(Form.feeder, lambda message: not laying_provided(message.text) and load_provided(message.text))
async def process_laying(message: Message, state: FSMContext) -> None:
    await state.update_data({'temp_load': message.text})
    await state.set_state(Form.laying)
    await message.answer("Wählen Sie bitte den Verlegeart des Kabels.\nVerwenden Sie bitte die Schaltflächen unten:",
                         reply_markup=ReplyKeyboardMarkup(keyboard=keyboard_laying().export(), resize_keyboard=True)),


@dispatcher.message(F.text.casefold().in_({'/hv', 'hv'}))
@dispatcher.message(Form.laying, lambda message: laying_provided(message.text, find_ref=True))
@dispatcher.message(Form.feeder, lambda message: laying_provided(message.text) and load_provided(message.text))
async def process_feeder(message: Message, state: FSMContext) -> None:
    current_state = await state.get_state()
    if current_state is not None:
        current_data = await state.get_data()
        if current_state != 'Form:laying':
            feeder = {f'feeder{len(current_data) + 1}': message.text}
        else:
            temp_load = current_data.pop('temp_load', None)
            temp_laying = laying_provided(message.text, find_ref=True, just_match=False)
            feeder = {f'feeder{len(current_data) + 1}': f'{temp_load}{temp_laying}'}
        await state.set_data(current_data)
        await state.update_data(feeder)

        current_feeder = next(iter(feeder.values()))
        preliminary_data = parse_input(current_feeder)
        preliminary_name = get_name(preliminary_data)
        await message.answer(f'Abgang  <i>{preliminary_name}</i> \nerfolgreich zu Liste hinzugefügt')

    await state.set_state(Form.feeder)
    await message.answer(
        "Geben Sie die Daten des Stromkreises ein.\n"
        "<i>Beispiel: UV-AV-EG 23kw 56m</i>",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[
                [
                    KeyboardButton(text="Fertig"),
                    KeyboardButton(text="Abbruch")
                ]
            ],
            resize_keyboard=True,
        ),
        parse_mode="HTML"
    )


@dispatcher.message(Form.project)
async def process_result(message: Message, state: FSMContext):

    project_number, project_name, switchboard = parse_project(message.text)
    await state.update_data({'project_number': project_number,
                             'project_name': project_name,
                             'switchboard': switchboard})
    raw_data = await state.get_data()
    await state.clear()
    await message.answer(f"Fertig! Unten ist das NSHV-Schema und\n"
                         f"die NSHV-Berechnung für das Projekt\n"
                         f"{project_number} {project_name}",
                         reply_markup=ReplyKeyboardRemove())
    filename = f"{project_number} {project_name}, {switchboard}"
    try:
        # One temporary folder per request (parallel users), CAD/PDF generation outside the event loop
        with tempfile.TemporaryDirectory(dir=OUTPUT_DIR) as out_dir:
            dxf_path, pdf_path = await asyncio.to_thread(summary, raw_data, out_dir)
            await message.answer_document(FSInputFile(dxf_path, filename=f"{filename}.dxf"))
            await message.answer_document(FSInputFile(pdf_path, filename=f"{filename}.pdf"))
    except Exception:
        logger.exception('Scheme generation failed for %s', filename)
        await message.answer('Ein Fehler ist bei der Erstellung des Schemas aufgetreten. '
                             'Überprüfen Sie bitte die Angaben der Stromkreise und versuchen Sie es erneut (/hv).')


@dispatcher.message(StateFilter(None), lambda message: section_provided(message.text))
async def process_reverse(message: Message):
    try:
        data = parse_reverse(message.text)
        if data is None:
            raise ValueError('Überprüfen Sie bitte die Richtigkeit Ihrer Angaben.')
        result = reverse_calc(data)
        await message.answer(format_reverse(data, result), parse_mode='HTML')
    except ValueError as error:
        await message.reply(f'{error}\nBeispiel: <i>5x16mm2 e1 30m</i> (siehe /quer)', parse_mode='HTML')
    except Exception:
        logger.exception('Reverse calculation failed: %s', message.text)
        await message.reply('Ein Fehler ist aufgetreten. Überprüfen Sie bitte die Richtigkeit Ihrer Angaben.')


@dispatcher.message(Form.laying)
@dispatcher.message(Form.feeder)
@dispatcher.message(lambda message: not load_provided(message.text))
async def process_error(message: Message) -> None:
    await message.answer('Überprüfen Sie bitte die Richtigkeit Ihrer Angaben. '
                         'Probieren Sie es noch mal:', reply_markup=ReplyKeyboardRemove())


def quick_hints(fdata: dict) -> str:
    """Explanations for values that could not be determined ('?')"""
    hints = []
    if '?' in fdata['section']:
        hints.append('Kein Querschnitt bis 7 parallele Kabel gefunden: Länge, Spannungsfall oder Verlegeart prüfen.')
    if '?' in fdata['cb_type']:
        hints.append('Der Strom ist größer als das größte Schutzorgan in der Tabelle.')
    return ''.join(f'\n\n{hint}' for hint in hints)


@dispatcher.message(StateFilter(None))
async def process_message(message: Message):
    try:
        parsed_data = parse_input(message.text)
        computed_data = calc(parsed_data)
        fdata = format_values(computed_data)

        await message.answer(f'<code>Verteiler:     {fdata["name"]}\n'
                             f'Leistung:      {fdata["power"]}\n'
                             f'Gleichz.-keit: {fdata["g"]}\n'
                             f'cos(f):        {fdata["phi"]}\n'
                             f'Spannung:      {fdata["voltage"]}\n'
                             f'Kabel:         {fdata["cable"]}\n'
                             f'Querschnitt:   {fdata["section"]}\n'
                             f'Kabellänge:    {fdata["length"]}\n'
                             f'Spannungsfall: {fdata["du"]}\n'
                             f'Verlegeart:    {fdata["laying"]}\n'
                             f'Schutzorgan:   {fdata["cb"]}\n'
                             f'S.-organ Typ:  {fdata["cb_type"]}\n'
                             f'Auslöser:      {fdata["release"]}\n'
                             f'Ausl.-strom:   {fdata["ib"]}</code>' + quick_hints(fdata),
                             parse_mode='HTML')

    except Exception:
        logger.info('Quick calculation failed: %s', message.text, exc_info=True)
        await message.reply('Ein Fehler ist aufgetreten. Überprüfen Sie bitte die Richtigkeit Ihrer Angaben.')


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit('Kein Bot-Token: Umgebungsvariable ELECTROBOT_TOKEN setzen oder Datei token.txt anlegen.')
    asyncio.run(dispatcher.start_polling(Bot(token=TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))))
