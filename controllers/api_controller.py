from flask import g, jsonify, request

from services.appointment_service import AppointmentService
from services.auth_service import AuthService
from services.directory_service import DirectoryService
from services.errors import ServiceError
from services.matchmaking_service import MatchmakingService
from services.notification_service import NotificationService
from services.user_service import UserService


class ApiController:
    def __init__(
        self,
        users: UserService,
        directory: DirectoryService,
        appointments: AppointmentService,
        matchmaking: MatchmakingService,
        auth: AuthService,
        notifications: NotificationService,
    ):
        self.users = users
        self.directory = directory
        self.appointments = appointments
        self.matchmaking = matchmaking
        self.auth = auth
        self.notifications = notifications

    @staticmethod
    def health():
        return jsonify({"status": "ok", "message": "CallMed API funcionando"})

    @staticmethod
    def healthz():
        return jsonify({"status": "ok", "service": "callmed-api"})

    @staticmethod
    def _payload():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            raise ServiceError("O corpo da requisição deve ser um objeto JSON", 400)
        return payload

    def login(self):
        payload = self._payload()
        email = payload.get("email")
        password = payload.get("senha")
        if not email or not password:
            raise ServiceError("E-mail e senha são obrigatórios", 400)
        return jsonify(self.auth.login(email, password))

    def users_collection(self):
        if request.method == "GET":
            return jsonify(self.users.list_users(g.authenticated_user))

        payload = self._payload()
        user = self.users.create_user(payload)
        return jsonify({"mensagem": "Usuário criado", "usuario": user}), 201

    def user_by_id(self, user_id):
        if request.method == "GET":
            return jsonify(self.users.get_user(user_id, g.authenticated_user))
        if request.method in {"PUT", "PATCH"}:
            user = self.users.update_user(
                user_id,
                self._payload(),
                g.authenticated_user,
            )
            return jsonify(user)
        return jsonify(self.users.delete_user(user_id, g.authenticated_user))

    def admins_collection(self):
        if request.method == "GET":
            return jsonify(self.users.list_admins(g.authenticated_user))
        admin = self.users.create_admin(self._payload())
        return jsonify(
            {"mensagem": "Administrador criado", "administrador": admin}
        ), 201

    def admin_by_id(self, admin_id):
        if request.method == "GET":
            return jsonify(self.users.get_admin(admin_id, g.authenticated_user))
        if request.method == "PUT":
            admin = self.users.update_admin(admin_id, self._payload())
            return jsonify(admin)
        return jsonify(self.users.delete_admin(admin_id))

    def register(self):
        user = self.users.create_user(
            self._payload(),
            frontend_fields=True,
            public_registration=True,
        )
        return jsonify({"mensagem": "Usuário criado", "usuario": user}), 201

    def profile(self, user_id):
        if request.method == "GET":
            return jsonify(
                self.users.get_profile(user_id, g.authenticated_user)
            ), 200
        return jsonify(
            self.users.update_profile(
                user_id,
                self._payload(),
                g.authenticated_user,
            )
        ), 200

    def current_profile(self):
        return jsonify(
            self.users.get_current_profile(g.authenticated_user)
        ), 200

    def accessibility_preferences(self):
        actor = g.authenticated_user
        if request.method == "GET":
            return jsonify(
                self.directory.get_accessibility_preferences(actor)
            )
        return jsonify(
            self.directory.save_accessibility_preferences(
                self._payload(),
                actor,
            )
        )

    def doctors_collection(self):
        if request.method == "GET":
            return jsonify(
                self.directory.list_records("medicos", g.authenticated_user)
            )
        record, status = self.directory.save_record(
            "medicos",
            self._payload(),
            g.authenticated_user,
            truthy_status=True,
        )
        return jsonify(record), status

    def patients_collection(self):
        if request.method == "GET":
            return jsonify(
                self.directory.list_records("pacientes", g.authenticated_user)
            )
        record, status = self.directory.save_record(
            "pacientes",
            self._payload(),
            g.authenticated_user,
            truthy_status=True,
        )
        return jsonify(record), status

    def doctor_by_id(self, doctor_id):
        actor = g.authenticated_user
        if request.method == "DELETE":
            return jsonify(
                self.directory.delete_record(
                    "medicos", doctor_id, "Médico", actor=actor
                )
            )
        if request.method == "PUT":
            return jsonify(
                self.directory.update_record(
                    "medicos",
                    doctor_id,
                    self._payload(),
                    "Médico",
                    actor,
                )
            )
        return jsonify(
            self.directory.get_record(
                "medicos", doctor_id, "Médico", actor, read=True
            )
        )

    def professional_profile(self):
        actor = g.authenticated_user
        if request.method == "PUT":
            return jsonify(
                self.directory.update_professional_profile(
                    self._payload(),
                    actor,
                )
            )
        return jsonify(self.directory.get_professional_profile(actor))

    def professional_validation_request(self):
        return jsonify(
            self.directory.request_professional_validation(
                self._payload(),
                g.authenticated_user,
            )
        ), 201

    def patient_by_id(self, patient_id):
        actor = g.authenticated_user
        if request.method == "DELETE":
            return jsonify(
                self.directory.delete_record(
                    "pacientes", patient_id, "Paciente", actor=actor
                )
            )
        if request.method == "PUT":
            return jsonify(
                self.directory.update_record(
                    "pacientes",
                    patient_id,
                    self._payload(),
                    "Paciente",
                    actor,
                )
            )
        return jsonify(
            self.directory.get_record(
                "pacientes", patient_id, "Paciente", actor, read=True
            )
        )

    def clinics_collection(self):
        if request.method == "GET":
            return jsonify(
                self.directory.list_records("clinicas", g.authenticated_user)
            )
        clinic, status = self.directory.save_record(
            "clinicas", self._payload(), g.authenticated_user
        )
        return jsonify(clinic), status

    def clinic_by_id(self, clinic_id):
        actor = g.authenticated_user
        if request.method == "GET":
            return jsonify(
                self.directory.get_record(
                    "clinicas", clinic_id, "Clínica", actor, read=True
                )
            )
        if request.method in {"PUT", "PATCH"}:
            return jsonify(
                self.directory.update_record(
                    "clinicas",
                    clinic_id,
                    self._payload(),
                    "Clínica",
                    actor,
                )
            )
        return jsonify(
            self.directory.delete_record(
                "clinicas",
                clinic_id,
                "Clínica",
                response_key="clinica",
                message="Clínica excluída",
                actor=actor,
            )
        )

    def specialties_collection(self):
        if request.method == "GET":
            return jsonify(
                self.directory.list_records(
                    "especialidades", g.authenticated_user
                )
            )
        record, status = self.directory.save_record(
            "especialidades",
            self._payload(),
            g.authenticated_user,
        )
        return jsonify(record), status

    def public_specialties_catalog(self):
        return jsonify(self.directory.list_active_specialties())

    def specialty_by_id(self, specialty_id):
        actor = g.authenticated_user
        if request.method == "GET":
            return jsonify(
                self.directory.get_record(
                    "especialidades",
                    specialty_id,
                    "Especialidade",
                    actor,
                    read=True,
                )
            )
        if request.method in {"PUT", "PATCH"}:
            return jsonify(
                self.directory.update_record(
                    "especialidades",
                    specialty_id,
                    self._payload(),
                    "Especialidade",
                    actor,
                )
            )
        return jsonify(
            self.directory.delete_record(
                "especialidades",
                specialty_id,
                "Especialidade",
                actor=actor,
            )
        )

    def history_collection(self):
        if request.method == "GET":
            return jsonify(self.directory.list_history(g.authenticated_user))
        item = self.directory.create_history(
            self._payload(), g.authenticated_user
        )
        return jsonify(item), 201

    def history_by_id(self, history_id):
        actor = g.authenticated_user
        if request.method == "GET":
            return jsonify(self.directory.get_history(history_id, actor))
        if request.method in {"PUT", "PATCH"}:
            return jsonify(
                self.directory.update_history(
                    history_id,
                    self._payload(),
                    actor,
                )
            )
        return jsonify(self.directory.delete_history(history_id, actor))

    def settings(self):
        if request.method == "GET":
            return jsonify(self.directory.get_settings(g.authenticated_user))
        if request.method == "DELETE":
            return jsonify(self.directory.delete_settings(g.authenticated_user))
        if request.method == "PUT":
            settings = self.directory.replace_settings(
                self._payload(), g.authenticated_user
            )
            return jsonify(settings)
        settings = self.directory.update_settings(
            self._payload(), g.authenticated_user
        )
        return jsonify(settings)

    def user_settings_collection(self):
        if request.method == "GET":
            return jsonify(
                self.directory.list_user_settings(g.authenticated_user)
            )
        setting = self.directory.create_user_setting(
            self._payload(), g.authenticated_user
        )
        return jsonify(setting), 201

    def user_setting_by_id(self, setting_id):
        actor = g.authenticated_user
        if request.method == "GET":
            return jsonify(self.directory.get_user_setting(setting_id, actor))
        if request.method in {"PUT", "PATCH"}:
            return jsonify(
                self.directory.update_user_setting(
                    setting_id,
                    self._payload(),
                    actor,
                )
            )
        return jsonify(
            self.directory.delete_user_setting(setting_id, actor)
        )

    def appointments_collection(self):
        if request.method == "GET":
            return jsonify(
                self.appointments.list_appointments_for(g.authenticated_user)
            )
        appointment, status = self.appointments.save_appointment(
            self._payload(), actor=g.authenticated_user
        )
        return jsonify(appointment), status

    def appointment_by_id(self, appointment_id):
        if request.method == "GET":
            return jsonify(
                self.appointments.get_appointment(
                    appointment_id, g.authenticated_user
                )
            )
        if request.method == "PUT":
            appointment, status = self.appointments.save_appointment(
                self._payload(),
                appointment_id=appointment_id,
                require_existing=True,
                actor=g.authenticated_user,
            )
            return jsonify(appointment), status
        return jsonify(
            self.appointments.delete_appointment(
                appointment_id, g.authenticated_user
            )
        )

    def calendar_agenda(self):
        filters = {
            "dataInicial": request.args.get("dataInicial"),
            "dataFinal": request.args.get("dataFinal"),
            "medicoId": request.args.get("medicoId"),
            "clinicaId": request.args.get("clinicaId"),
            "status": request.args.get("status"),
            "especialidade": request.args.get("especialidade"),
            "modalidade": request.args.get("modalidade"),
            "busca": request.args.get("busca"),
            "paciente": request.args.get("paciente"),
            "incluirDemonstracao": request.args.get(
                "incluirDemonstracao", "false"
            ),
        }
        return jsonify(
            self.appointments.get_calendar(
                g.authenticated_user,
                filters,
            )
        )

    def calendar_block(self):
        return jsonify(
            self.appointments.save_block(
                self._payload(),
                g.authenticated_user,
            )
        ), 201

    def calendar_block_by_id(self, block_id):
        return jsonify(
            self.appointments.delete_block(
                block_id,
                g.authenticated_user,
            )
        )

    def professional_summary(self):
        return jsonify(
            self.appointments.get_professional_summary(
                g.authenticated_user,
                period=request.args.get("periodo", "mes"),
                date_from=request.args.get("dataInicial"),
                date_to=request.args.get("dataFinal"),
            )
        )

    def professional_patients(self):
        return jsonify(
            self.appointments.list_linked_patients(
                g.authenticated_user,
                page=request.args.get("pagina", 1),
                page_size=request.args.get("porPagina", 20),
                search=request.args.get("busca", ""),
                filtro=request.args.get("filtro", "todos"),
                data_from=request.args.get("dataInicial", ""),
                data_to=request.args.get("dataFinal", ""),
            )
        )

    def professional_patient_detail(self, patient_id):
        return jsonify(
            self.appointments.get_linked_patient_detail(
                patient_id,
                g.authenticated_user,
            )
        )

    def reschedule_appointment(self, appointment_id):
        appointment, status = self.appointments.reschedule_appointment(
            appointment_id,
            self._payload(),
            g.authenticated_user,
        )
        return jsonify(appointment), status

    def legacy_agenda(self):
        if request.method == "GET":
            return jsonify(
                self.appointments.list_appointments_for(g.authenticated_user)
            )
        appointment = self.appointments.create_legacy_appointment(
            self._payload(), g.authenticated_user
        )
        return jsonify(appointment), 201

    def delete_appointment(self, appointment_id):
        return jsonify(
            self.appointments.delete_appointment(
                appointment_id, g.authenticated_user
            )
        )

    def notifications_collection(self):
        if request.method == "GET":
            return jsonify(
                self.notifications.list_notifications(
                    g.authenticated_user,
                    category=request.args.get("categoria"),
                )
            )
        if request.method == "PUT":
            return jsonify(
                self.notifications.mark_all_read(g.authenticated_user)
            )
        raise ServiceError("Método não permitido", 405)

    def notifications_unread(self):
        return jsonify(
            self.notifications.unread_count(g.authenticated_user)
        )

    def notification_by_id(self, notification_id):
        if request.method == "PATCH":
            return jsonify(
                self.notifications.mark_read(
                    notification_id, g.authenticated_user
                )
            )
        raise ServiceError("Método não permitido", 405)

    def matchmaking_result(self, triage=False):
        payload = self._payload()
        patient_id = payload.get("paciente_id", payload.get("pacienteId"))
        need_value = payload.get(
            "necessidade",
            payload.get("texto", payload.get("query", "")),
        )
        need = need_value.strip() if isinstance(need_value, str) else ""
        triage_id = payload.get("triagemId", payload.get("triageId"))
        if triage_id is not None and not isinstance(triage_id, str):
            raise ServiceError("triagemId inválido", 400)
        if triage and triage_id is None:
            raise ServiceError(
                "Conclua a pré-triagem em /api/triagem/conversas antes de buscar profissionais",
                400,
            )
        if not patient_id and not triage_id:
            return jsonify({"erro": "paciente_id é obrigatório"}), 400
        doctor_name = payload.get("medico", payload.get("profissional"))
        clinic = payload.get("clinica", payload.get("clinic"))
        clinic_id = payload.get("clinicaId", payload.get("clinicId"))
        need = need or str(payload.get("q", "") or "").strip()
        location = payload.get("localizacao", payload.get("cidade"))
        city = payload.get("city", payload.get("cidade", payload.get("localizacao")))
        modality = payload.get("modalidade", payload.get("modality"))
        period = payload.get("periodo", payload.get("periodoHorario"))
        neighborhood = payload.get("bairro", payload.get("neighborhood"))
        latitude = payload.get("latitude")
        longitude = payload.get("longitude")
        radius_km = payload.get("raioKm", payload.get("raio_km"))
        gender_preference = payload.get(
            "generoProfissional",
            payload.get("genero_profissional"),
        )
        gender_mandatory = payload.get(
            "generoObrigatorio",
            payload.get("genero_obrigatorio", False),
        )
        if not any(
            (
                need or payload.get("q"),
                doctor_name,
                clinic,
                clinic_id,
                location,
                modality,
                period,
                neighborhood,
                gender_preference,
                latitude,
                longitude,
                radius_km,
                payload.get("data", payload.get("available_date")),
                payload.get("especialidade", payload.get("specialty")),
                triage_id,
            )
        ):
            return jsonify({"erro": "Informe médico, especialidade, clínica ou localização"}), 400

        symptoms = payload.get("sintomas", payload.get("sintoma", []))
        result = self.matchmaking.build_response(
            patient_id,
            need,
            symptoms,
            payload.get("data", payload.get("available_date")),
            payload.get("hora"),
            actor=g.authenticated_user,
            triage_id=triage_id,
            specialty=payload.get("especialidade", payload.get("specialty")),
            doctor_name=doctor_name,
            clinic=clinic,
            clinic_id=clinic_id,
            location=location,
            modality=modality,
            period=period,
            neighborhood=neighborhood,
            latitude=latitude,
            longitude=longitude,
            radius_km=radius_km,
            city=city,
            price_min=payload.get("price_min", payload.get("preco_min")),
            price_max=payload.get("price_max", payload.get("preco_max")),
            insurance=payload.get("insurance", payload.get("convenio")),
            gender_preference=gender_preference,
            gender_mandatory=gender_mandatory,
            page=payload.get("pagina", payload.get("page", 1)),
            page_size=payload.get("porPagina", payload.get("pageSize", 20)),
            sort_by=payload.get("ordenacao", payload.get("sort", "relevance")),
            mode=payload.get("modo"),
        )
        return jsonify(result), 200

    def doctor_availability(self, doctor_id):
        self.directory.get_doctor_for_availability(
            doctor_id, g.authenticated_user
        )
        date = request.args.get("data")
        hours = request.args.getlist("hora")
        clinic_id = request.args.get("clinicaId")
        modality = request.args.get("modalidade")
        return jsonify(
            self.appointments.get_availability(
                doctor_id,
                date,
                hours or None,
                clinic_id=clinic_id,
                modality=modality,
            )
        )
