"""Explainable procurement screening model, not a calibrated default probability."""
from datetime import datetime, timezone
from math import log2

VERSION = "2.1"


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None


def evaluate(identity, saved=None, criteria=(), now=None):
    now = now or datetime.now(timezone.utc)
    saved = saved or {}
    blocks = []

    def add(key, title, weight, penalty, coverage, facts, formula, sources, explanation):
        penalty = round(min(weight, max(0, penalty)), 2)
        unknown = round((weight - penalty) * (1 - coverage), 2)
        reserve = 0
        blocks.append(dict(id=key, title=title, weight=weight, risk_penalty=penalty,
                           uncertainty=reserve, deduction=round(penalty + reserve, 2),
                           unknown_capacity=unknown, coverage=round(100 * coverage), facts=facts,
                           formula=formula, sources=sources, explanation=explanation))

    history = identity.get("contract_history")
    if history:
        completed = number(history.get("completed")) or 0
        stopped = number(history.get("terminated")) or 0
        closed = completed + stopped
        rate = stopped / closed if closed else 0
        continuity = 18 * rate
        experience = 0
        add("contracts", "Участие в закупках", 30, continuity + experience,
            1 if history.get("complete") else .5,
            [f"Исполнено: {completed}; прекращено: {stopped}; закрытых контрактов: {closed}.",
             f"Доля прекращённых среди закрытых: {rate:.2%}.",
             f"Снижение за долю прекращений: {continuity:.2f} балла. За количество исполненных контрактов баллы не снимаются.",
             "Охват: 44-ФЗ, публикации с 01.01.2024, максимум 5000 контрактов.",
             "Выборка полная в указанном охвате." if history.get("complete") else "Выборка неполная: " + str(history.get("incomplete_reason") or "достигнут лимит")],
            f"18 × {stopped} / {closed or 1}; штраф за объём опыта = 0",
            history.get("sources", []) + history.get("query_sources", []) + [{"label": "Интерфейс контрактов", "url": history["url"]}],
            "Прекращение — показатель непрерывности исполнения, а не доказательство вины. Текущие и аннулированные контракты не входят в знаменатель. Количество исполненных контрактов показывается для контекста и не даёт самостоятельного штрафа. При отсутствии закрытых контрактов снижение равно нулю. Победы в торгах не подменяют исполнение, но отсутствие ответа об исполнении также не означает нулевой опыт.")
    else:
        add("contracts", "Участие в закупках", 30, 0, 0,
            ["Сведения об исполнении 44-ФЗ пока не получены. Доступные участия, победы и договоры других видов показаны в этом же пункте."],
            "История не получена: снижение 0; отсутствие ответа не считается отсутствием опыта",
            saved.get("context", []), "Данные запрашиваются автоматически. Неполученный ответ снижает полноту проверки, но не балл контрагента.")

    registered = identity.get("registered")
    age = None
    if registered:
        for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
            try:
                age = max(0, (now.date() - datetime.strptime(registered, fmt).date()).days / 365.25)
                break
            except (ValueError, TypeError):
                continue
    fns_sources = identity.get("context", [])
    if identity.get("excerpt_url"):
        fns_sources = [{"label": "Официальная выписка ФНС", "url": identity["excerpt_url"]}]
    ceased_on = identity.get("ceased_on")
    add("age", "Регистрация и срок существования", 10, 10 if ceased_on else 0,
        1 if age is not None else 0,
        [f"Дата регистрации: {registered or 'не получена'}.", f"Срок после регистрации: {age:.2f} года." if age is not None else "Возраст не установлен.",
         f"В доступной части выписки найдена дата прекращения: {ceased_on}." if ceased_on else "Дата прекращения в обработанной части выписки не извлечена; это не самостоятельное подтверждение действующего статуса."],
        "В выписке найдена дата прекращения: 10" if ceased_on else "Возраст не влияет на балл",
        fns_sources, "За возраст бизнеса баллы не снимаются: ни за 25 лет, ни за короткий срок работы. Возраст — справочный показатель. Отдельное снижение возможно только при извлечённой из выписки дате прекращения деятельности.")

    registers = identity.get("public_registers", {})
    registry_sources = [{"label": "Ответ источника РНП и Федресурса", "url": registers["url"]}] if registers.get("url") else []
    registers_current = registers.get("_source", {}).get("status", "fresh") not in ("stale", "saved")
    rnp = registers.get("rnp", {}) if registers_current else {}
    active = number(rnp.get("active")) if not rnp.get("error") else None
    historical = saved.get("rnp") or {}
    historical_penalty = 8 if historical.get("sources") else 0
    active_penalty = min(25, 15 + 5 * log2(1 + active)) if active else 0
    rnp_penalty = max(active_penalty, historical_penalty)
    add("rnp", "Реестр недобросовестных поставщиков", 25, rnp_penalty,
        .8 if active is not None else (.3 if historical_penalty else 0),
        [f"Действующих записей по ответу источника: {active if active is not None else 'не установлено'}.",
         f"Время проверки источником: {registers.get('checked_at') or 'не указано'}.",
         historical.get("description", "Сохранённого документального основания включения нет.")],
        f"max(исторический сигнал {historical_penalty}, min(25; 15 + 5 × log₂(1 + {active})))" if active else f"Текущий сигнал 0; исторический сигнал {historical_penalty}; берётся максимум",
        registry_sources + historical.get("sources", []),
        "Одна действующая запись даёт 20 баллов снижения, следующие увеличивают его плавно до 25. Историческое решение не объявляется действующей записью; его отдельный сигнал ограничен 8 баллами и не складывается с текущим. Ответ получен через вторичный источник: полнота блока 80%, оставшаяся неопределённость показана отдельно.")

    bank = registers.get("bankrot", {}) if registers_current else {}
    cases = number(bank.get("cases")) if not bank.get("error") else None
    outside = number(bank.get("out_of_court")) or 0
    intentions = number(bank.get("intentions")) or 0
    status = str(bank.get("status") or "").strip().lower()
    active_statuses = {"конкурсное производство", "наблюдение", "внешнее управление", "финансовое оздоровление", "реструктуризация долгов гражданина", "реализация имущества гражданина"}
    current_bankruptcy = status in active_statuses
    bank_historical = 8 if saved.get("bankruptcy", {}).get("sources") else 0
    proceedings = (cases or 0) + outside
    bank_penalty = 20 if current_bankruptcy else max(bank_historical, min(14, 10 * proceedings / (proceedings + 2) + 4 * intentions / (intentions + 2)))
    bank_sources = registry_sources + saved.get("bankruptcy", {}).get("sources", [])
    if str(bank.get("url", "")).startswith("https://fedresurs.ru/"):
        bank_sources.append({"label": "Карточка в Федресурсе", "url": bank["url"]})
    add("bankruptcy", "Банкротные сведения", 20, bank_penalty,
        1 if current_bankruptcy else (.6 if cases is not None else (.3 if bank_historical else 0)),
        [f"Дел: {cases if cases is not None else 'не установлено'}; внесудебных процедур: {bank.get('out_of_court', 'не установлено')}; сообщений о намерении: {bank.get('intentions', 'не установлено')}.",
         f"Статус в ответе: {bank.get('status') or 'не указан'}.",
         "Сведения о делах не доказывают, что процедура действует сейчас."],
        "Подтверждённая активная процедура: 20" if current_bankruptcy else f"max(исторический сигнал {bank_historical}; min(14; 10 × {proceedings} / ({proceedings} + 2) + 4 × {intentions} / ({intentions} + 2)))",
        bank_sources, "Количество дел и сообщений используется как сигнал для изучения, а не вывод о банкротстве. При ответе только со счётчиками полнота блока 60%: актуальные стадии не подтверждены. Только точный активный статус даёт критический сигнал; сохранённый старый документ даёт исторический сигнал 8, а не утверждение об активной процедуре. Нулевые счётчики не объявляются полной проверкой всех процедур.")

    legal_sources = []
    for key in ("terminated", "judgments"):
        legal_sources += saved.get(key, {}).get("sources", [])
    unique = {entry["url"]: entry for entry in legal_sources}
    events = len(unique)
    penalty = 15 * events / (events + 2)
    add("legal", "Подтверждённые нарушения и судебные акты", 15, penalty, .5 if events else 0,
        [f"Уникальных документов с подтверждённым негативным основанием: {events}."] +
        [saved[key]["description"] for key in ("terminated", "judgments") if saved.get(key, {}).get("sources")],
        f"15 × {events} / ({events} + 2)", list(unique.values()),
        "Учитываются только документы с установленной виной при расторжении или вступившим в силу негативным решением по исполнению. Одна и та же ссылка не учитывается дважды. Число документов не равно числу независимых нарушений. Положительное решение и жалоба самого поставщика сюда не входят. Автоматические ответы контрактного реестра не заменяют проверку судебных актов. Сохранённые документы дают частичное покрытие (50%); отсутствие найденного документа не означает отсутствие споров.")

    participation = identity.get("procurement_summary") or {}
    participation_facts = (
        [f'Участий в торгах по Saby: {participation["participated"]}; побед: {participation["won"]}.',
         "Это сведения об участиях и победах; они не являются подтверждением исполнения.",
         "Показатели из сохранённого ответа; новая актуальность не подтверждена." if participation.get("_source", {}).get("status") in ("saved", "stale") else "Ответ источника получен в текущей проверке."]
        if participation else ["Сведения об участиях и победах пока не получены или не раскрываются источником."]
    )
    general = blocks[0]
    general["facts"] = participation_facts + general["facts"]
    if participation:
        general["sources"] = [{"label": "Участия и победы Saby", "url": participation["url"]}] + general["sources"]
    other = identity.get("contracts223")
    if other:
        general["facts"].append(f'Договоров 223-ФЗ с совпавшим ИНН в полученной выборке: {other["count"]}. Статус исполнения этим источником не предоставлен.')
        general["sources"] += other.get("sources", []) + other.get("query_sources", [])
    else:
        general["facts"].append("Сведения о договорах 223-ФЗ в этой проверке пока не получены.")
    general["explanation"] = ("Пункт объединяет доступные сведения об участии в закупках из разных источников. Участия, победы, договоры 223-ФЗ и завершённые контракты 44-ФЗ не складываются в одно число. Снижение в текущей формуле связано только с долей прекращений в полученной выборке 44-ФЗ; за неизвестные данные и количество участий баллы не снимаются. " + general["explanation"])

    for index, title in ((1, "Жалобы в УФАС"), (2, "Российская продукция"), (3, "Аффилированность и связи")):
        item = criteria[index] if len(criteria) > index else {}
        add("info-" + str(index), title, 0, 0, 1,
            [item.get("status", "Проверка выполняется"), item.get("description", "")],
            "0 баллов: информационный критерий", item.get("sources", []),
            {1: "Подача жалобы — право участника. Необоснованная жалоба сама по себе не доказывает недобросовестность.",
             2: "Регистрация производителя не доказывает происхождение всех поставок. Посредник может поставлять российскую продукцию без собственной записи в реестре.",
             3: "Общие лица показывают связь, но не доказывают конфликт интересов или сговор. Без подтверждённого конфликта баллы не снимаются."}[index])

    fact_total = round(sum(b["risk_penalty"] for b in blocks), 2)
    reserve_total = round(sum(b["uncertainty"] for b in blocks), 2)
    unknown_total = round(sum(b["unknown_capacity"] for b in blocks), 2)
    score = round(max(0, 100 - fact_total - reserve_total), 1)
    lower = round(max(0, 100 - fact_total - unknown_total), 1)
    upper = round(max(0, 100 - fact_total), 1)
    cap = 19 if ceased_on else (39 if current_bankruptcy else (49 if active else 100))
    cap_delta = round(max(0, score - cap), 1)
    if cap < 100:
        add("critical", "Ограничение при критическом сигнале", 0, 0, 1,
            [f"Дата прекращения в выписке ФНС: {ceased_on}" if ceased_on else ("Активная процедура банкротства" if current_bankruptcy else "Источник сообщил о действующей записи РНП")],
            f"min(предварительный индекс {score}; {cap}) = {min(score, cap)}",
            fns_sources if ceased_on else (bank_sources if current_bankruptcy else registry_sources),
            "Критический сигнал не компенсируется большим количеством успешных контрактов. Это правило модели первичного отбора, не установленный законом рейтинг.")
        blocks[-1]["deduction"] = cap_delta
        blocks[-1]["risk_penalty"] = cap_delta
        score, lower, upper = min(score, cap), min(lower, cap), min(upper, cap)
    coverage = round(sum(b["weight"] * b["coverage"] / 100 for b in blocks))
    risk = "low" if score >= 80 else "medium" if score >= 50 else "high"
    label = {"low": "Низкий риск по модели", "medium": "Средний риск по модели", "high": "Высокий риск по модели"}[risk]
    if score == 100 and cap == 100:
        label = "Снижения по полученным сведениям нет"
    if coverage < 40 and cap == 100:
        risk, label = "unknown", "Низкая полнота проверки"
    return dict(score=score, risk=risk, risk_label=label, scoring_version=VERSION,
                assessment_label="Предварительная оценка по модели 2.1",
                evidence_coverage=coverage, score_lower=lower, score_upper=upper,
                fact_deduction=fact_total, uncertainty_deduction=reserve_total,
                critical_deduction=cap_delta, score_details=blocks,
                score_explanation=f"100 − {fact_total} по полученным сигналам − {cap_delta} критическое ограничение ≈ {score}. За неполноту данных: 0.",
                model_notice="Экспертная модель первичной проверки; не вероятность дефолта и не официальный рейтинг. Полнота — доля покрытых блоков в выбранном охвате, а не статистическая достоверность. Неизвестные сведения не уменьшают балл. Отсутствие найденных нарушений не доказывает их отсутствие: смотрите полноту и охват проверки.")
