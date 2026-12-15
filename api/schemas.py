"""So'rov va javob shakllari. Frontend turlari shulardan generatsiya qilinadi (npm run gen:api).
Qiymatlar tekshiruvi services/fields.py da: bu yerda faqat turi tekshiriladi."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from services import features, fields

ProjectType = Literal[fields.PROJECT_TYPES]
ProjectStatus = Literal[fields.PROJECT_STATUSES]
ExpenseCategory = Literal[fields.EXPENSE_CATEGORIES]
PaymentMethod = Literal[fields.PAYMENT_METHODS]
EquipmentCategory = Literal[fields.EQUIPMENT_CATEGORIES]
EquipmentStatus = Literal[fields.EQUIPMENT_STATUSES]
Language = Literal[tuple(features.LANGUAGES)]
DeleteKind = Literal[tuple(fields.KINDS)]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Patch(In):
    updated_at: str | None = None  # ekranda ko'rinib turgan nusxaniki; mos kelmasa 409

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True, exclude={"updated_at"})


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None


class ErrorBody(BaseModel):
    code: str
    message: str
    candidates: list[dict[str, Any]] | None = None


class ErrorOut(BaseModel):
    error: ErrorBody


# --- kirish va sozlamalar ---


class AuthIn(In):
    init_data: str


class Settings(BaseModel):
    name: str | None
    tz: str
    brief_time: str
    brief_enabled: bool
    calls_enabled: bool
    language: Language
    modules: dict[str, bool]


class AuthOut(BaseModel):
    token: str
    expires_at: str


class ModuleInfo(BaseModel):
    key: str
    title: str
    hint: str


class Options(BaseModel):
    project_types: list[ProjectType]
    project_statuses: list[ProjectStatus]
    expense_categories: list[ExpenseCategory]
    payment_methods: list[PaymentMethod]
    equipment_categories: list[EquipmentCategory]
    equipment_statuses: list[EquipmentStatus]
    languages: list[Language]
    modules: list[ModuleInfo]


class Me(BaseModel):
    id: int
    today: str
    settings: Settings
    options: Options


class SettingsPatch(In):
    name: str | None = None
    tz: str | None = None
    brief_time: str | None = None
    brief_enabled: bool | None = None
    calls_enabled: bool | None = None
    language: Language | None = None
    modules: dict[str, bool] | None = None


# --- yozuvlar ---


class Project(BaseModel):
    id: int
    client_id: int
    client_name: str
    client_phone: str | None
    title: str
    type: ProjectType
    status: ProjectStatus
    shoot_date: str | None
    shoot_time: str | None
    location: str | None
    price: int | None
    deadline: str | None
    notes: str | None
    paid: int
    spent: int
    debt: int
    profit: int
    cash_profit: int
    delivered_on: str | None
    updated_at: str


class DeadlineProject(Project):
    days_left: int


class Payment(BaseModel):
    id: int
    project_id: int
    amount: int
    paid_on: str
    method: PaymentMethod | None
    notes: str | None
    updated_at: str


class Expense(BaseModel):
    id: int
    project_id: int | None
    amount: int
    category: ExpenseCategory
    description: str | None
    spent_on: str
    updated_at: str


class FileRecord(BaseModel):
    id: int
    project_id: int
    disk: str
    path: str | None
    size_gb: float | None
    has_backup: bool
    delete_after: str | None
    updated_at: str


class FileItem(FileRecord):
    project_title: str
    project_status: ProjectStatus
    client_name: str


class StatusChange(BaseModel):
    id: int
    from_status: ProjectStatus | None
    to_status: ProjectStatus
    changed_on: str


class ProjectDetail(Project):
    payments: list[Payment]
    expenses: list[Expense]
    files: list[FileRecord]
    history: list[StatusChange]


class ProjectIn(In):
    client_id: int | None = None
    client_name: str | None = None
    client_phone: str | None = None
    new_client: bool = False
    title: str | None = None
    type: ProjectType
    shoot_date: str | None = None
    shoot_time: str | None = None
    location: str | None = None
    price: int | None = None
    deadline: str | None = None
    notes: str | None = None
    advance: int | None = None
    advance_method: PaymentMethod | None = None


class ProjectPatch(Patch):
    client_id: int | None = None
    title: str | None = None
    type: ProjectType | None = None
    shoot_date: str | None = None
    shoot_time: str | None = None
    location: str | None = None
    price: int | None = None
    deadline: str | None = None
    notes: str | None = None


class ProjectSaved(BaseModel):
    project: Project
    conflicts: list[Project]  # shu kungi boshqa s'yomkalar


class StatusIn(In):
    status: ProjectStatus
    updated_at: str | None = None


class Client(BaseModel):
    id: int
    name: str
    phone: str | None
    notes: str | None
    updated_at: str


class ClientSaved(Client):
    created: bool  # false: aynan shu ismli mijoz oldindan bor edi


class ClientItem(Client):
    projects: int
    total_paid: int
    total_debt: int


class ClientDetail(BaseModel):
    client: Client
    projects: list[Project]
    total_paid: int
    total_debt: int


class ClientIn(In):
    name: str
    phone: str | None = None
    notes: str | None = None
    force_new: bool = False


class ClientPatch(Patch):
    name: str | None = None
    phone: str | None = None
    notes: str | None = None


class Task(BaseModel):
    id: int
    project_id: int | None
    title: str
    due_date: str | None
    due_time: str | None
    done_at: str | None
    updated_at: str


class TaskIn(In):
    title: str
    due_date: str | None = None
    due_time: str | None = None
    project_id: int | None = None


class TaskPatch(Patch):
    title: str | None = None
    due_date: str | None = None
    due_time: str | None = None
    project_id: int | None = None


class DoneIn(In):
    done: bool


class Reminder(BaseModel):
    id: int
    text: str
    remind_at: str  # foydalanuvchi zonasida 'YYYY-MM-DD HH:MM'


class ReminderIn(In):
    text: str
    remind_at: str


class Equipment(BaseModel):
    id: int
    name: str
    category: EquipmentCategory
    serial: str | None
    price: int | None
    status: EquipmentStatus
    holder: str | None
    return_date: str | None
    notes: str | None
    updated_at: str


class EquipmentReturn(Equipment):
    days_left: int


class EquipmentIn(In):
    name: str
    category: EquipmentCategory
    serial: str | None = None
    price: int | None = None
    status: EquipmentStatus = fields.AVAILABLE
    holder: str | None = None
    return_date: str | None = None
    notes: str | None = None


class EquipmentPatch(Patch):
    name: str | None = None
    category: EquipmentCategory | None = None
    serial: str | None = None
    price: int | None = None
    status: EquipmentStatus | None = None
    holder: str | None = None
    return_date: str | None = None
    notes: str | None = None


class Checklist(BaseModel):
    date: str
    shoots: list[Project]
    equipment: list[Equipment]
    steps: list[str]


class FileIn(In):
    project_id: int
    disk: str
    path: str | None = None
    size_gb: float | None = None
    has_backup: bool = False
    delete_after: str | None = None


class FilePatch(Patch):
    project_id: int | None = None
    disk: str | None = None
    path: str | None = None
    size_gb: float | None = None
    has_backup: bool | None = None
    delete_after: str | None = None


class FileAlerts(BaseModel):
    to_delete: list[FileItem]
    no_backup: list[FileItem]


class Template(BaseModel):
    id: int
    name: str
    body: str
    updated_at: str


class TemplateIn(In):
    name: str
    body: str


class TemplatePatch(Patch):
    name: str | None = None
    body: str | None = None


class FillIn(In):
    project_id: int | None = None


class Filled(BaseModel):
    text: str
    missing: list[str]


# --- pul ---


class PaymentIn(In):
    project_id: int
    amount: int
    paid_on: str | None = None
    method: PaymentMethod | None = None
    notes: str | None = None


class PaymentPatch(Patch):
    project_id: int | None = None
    amount: int | None = None
    paid_on: str | None = None
    method: PaymentMethod | None = None
    notes: str | None = None


class PaymentSaved(BaseModel):
    payment: Payment
    project: Project
    overpaid: int


class ExpenseIn(In):
    amount: int
    category: ExpenseCategory
    description: str | None = None
    spent_on: str | None = None
    project_id: int | None = None


class ExpensePatch(Patch):
    amount: int | None = None
    category: ExpenseCategory | None = None
    description: str | None = None
    spent_on: str | None = None
    project_id: int | None = None


MoneyKind = Literal["payment", "expense"]


class MoneyRow(BaseModel):
    kind: MoneyKind
    id: int
    amount: int
    day: str
    category: ExpenseCategory | None
    method: PaymentMethod | None
    note: str | None
    project_id: int | None
    project_title: str | None
    client_id: int | None
    client_name: str | None
    updated_at: str


class MoneyPage(BaseModel):
    items: list[MoneyRow]
    next_cursor: str | None
    income: int
    expense: int
    count: int


class Debt(BaseModel):
    project_id: int
    title: str
    client_id: int
    client_name: str
    client_phone: str | None
    price: int
    paid: int
    debt: int
    status: ProjectStatus
    days_since_delivery: int | None


class Debts(BaseModel):
    total: int
    count: int
    debts: list[Debt]


class DebtMessageIn(In):
    send: bool = False  # true: matn bot chatiga yuboriladi, forward qilish uchun


class TextOut(BaseModel):
    text: str


class CategorySum(BaseModel):
    category: ExpenseCategory
    amount: int
    count: int


class TypeSum(BaseModel):
    type: ProjectType
    income: int
    expense: int
    profit: int
    projects: int


class ClientSum(BaseModel):
    client_id: int
    name: str
    amount: int


class Summary(BaseModel):
    start: str
    end: str
    income: int
    expense: int
    net: int
    expenses_by_category: list[CategorySum]
    by_project_type: list[TypeSum]
    top_clients: list[ClientSum]


class FlowPoint(BaseModel):
    period: str
    income: int
    expense: int


class ProjectSum(BaseModel):
    project_id: int
    title: str
    income: int
    expense: int
    profit: int


class Report(BaseModel):
    current: Summary
    previous: Summary
    by: Literal["day", "month"]
    flow: list[FlowPoint]
    by_project: list[ProjectSum]
    delivered: int


# --- umumiy ekranlar ---


class Today(BaseModel):
    date: str
    shoots: list[Project]
    deadlines: list[DeadlineProject]
    waiting: list[Project]
    tasks: list[Task]
    reminders: list[Reminder]
    returns: list[EquipmentReturn]
    files: FileAlerts
    debt_count: int
    debt_total: int
    month: Summary


class Calendar(BaseModel):
    shoots: list[Project]
    deadlines: list[Project]
    tasks: list[Task]


class ExportIn(In):
    format: Literal["xlsx", "csv", "json"]


class DeleteIn(In):
    kind: DeleteKind
    id: int


class DeleteAsk(BaseModel):
    token: str
    description: str


class Ok(BaseModel):
    ok: Literal[True] = True
