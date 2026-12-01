from datetime import datetime, time, timedelta

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import ActivitatExtra, HorariConserge, Instalacio, PlantillaReserva, Reserva


class EntityReservationTitleTests(TestCase):
    def setUp(self):
        self.entity = User.objects.create_user(
            username='clubcorbera', password='test-password', first_name='CLUBCORBERA'
        )
        self.other_entity = User.objects.create_user(
            username='altreclub', password='test-password', first_name='ALTRECLUB'
        )
        self.space = Instalacio.objects.create(nom='Pavelló')
        self.reservation = Reserva.objects.create(
            entitat=self.entity,
            instalacio=self.space,
            activitat='CLUBCORBERA: Entrenament',
            inici=timezone.make_aware(datetime(2030, 4, 1, 18, 0)),
            final=timezone.make_aware(datetime(2030, 4, 1, 19, 0)),
            estat='validada',
        )

    def test_entity_can_change_title_of_its_own_calendar_reservation(self):
        self.client.force_login(self.entity)
        response = self.client.post(
            reverse('modificar_titol_reserva_entitat', args=[self.reservation.pk]),
            {'titol': 'Partit amistós'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'ok')
        self.reservation.refresh_from_db()
        self.assertEqual(self.reservation.activitat, 'CLUBCORBERA: Partit amistós')

    def test_entity_cannot_change_another_entities_title(self):
        self.client.force_login(self.other_entity)
        response = self.client.post(
            reverse('modificar_titol_reserva_entitat', args=[self.reservation.pk]),
            {'titol': 'Canvi indegut'},
        )

        self.assertEqual(response.status_code, 403)
        self.reservation.refresh_from_db()
        self.assertEqual(self.reservation.activitat, 'CLUBCORBERA: Entrenament')


    def test_calendar_and_title_endpoint_require_the_linked_entity(self):
        self.reservation.entitat = self.other_entity
        self.reservation.save(update_fields=['entitat'])
        self.client.force_login(self.entity)

        events = self.client.get(reverse('api_reserves')).json()
        event = next(event for event in events if event['id'] == self.reservation.pk)
        self.assertFalse(event['extendedProps']['pot_editar_entitat'])
        response = self.client.post(
            reverse('modificar_titol_reserva_entitat', args=[self.reservation.pk]),
            {'titol': 'Canvi indegut'},
        )
        self.assertEqual(response.status_code, 403)


class RejectedReservationCalendarTests(TestCase):
    def test_rejected_reservation_is_kept_as_record_but_hidden_from_calendar(self):
        technician = User.objects.create_user(
            username='tecnic', password='test-password', is_staff=True
        )
        space = Instalacio.objects.create(nom='Pavelló')
        start = timezone.make_aware(datetime(2030, 4, 1, 18, 0))
        reservation = Reserva.objects.create(
            entitat=technician,
            instalacio=space,
            activitat='CLUBCORBERA: Entrenament',
            inici=start,
            final=start + timedelta(hours=1),
            estat='pendent',
        )
        self.client.force_login(technician)

        response = self.client.post(
            reverse('accio_reserva'),
            {'id': reservation.pk, 'accio': 'editar', 'estat': 'rebutjada'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['estat_final'], 'rebutjada')

        calendar_response = self.client.get(
            reverse('api_reserves'),
            {'start': '2030-04-01T00:00:00+02:00', 'end': '2030-04-02T00:00:00+02:00'},
        )
        self.assertEqual(calendar_response.status_code, 200)
        self.assertNotIn(reservation.pk, [event['id'] for event in calendar_response.json()])
        self.assertTrue(Reserva.objects.filter(pk=reservation.pk, estat='rebutjada').exists())


    def test_concierge_can_resolve_pending_reservations_with_matching_extra_ids(self):
        concierge = User.objects.create_user(username='conserge', is_staff=True)
        concierge.groups.add(Group.objects.create(name='Conserge'))
        space = Instalacio.objects.create(nom='Pavelló')
        start = timezone.now() + timedelta(days=7)
        reservations = [
            Reserva.objects.create(
                entitat=concierge,
                instalacio=space,
                activitat='Entrenament',
                inici=start,
                final=start + timedelta(hours=1),
                estat='pendent',
            )
            for _ in range(2)
        ]
        extra = ActivitatExtra.objects.create(
            pk=reservations[0].pk,
            titol='Avís',
            data=start.date(),
            inici=time(12),
            final=time(13),
        )
        self.client.force_login(concierge)
        self.assertContains(self.client.get(reverse('inici')), 'id="btn-toggle-gestio"')

        for reservation, status, pending in zip(reservations, ('rebutjada', 'validada'), (1, 0)):
            response = self.client.post(
                reverse('accio_reserva'),
                {'id': reservation.pk, 'accio': 'editar', 'estat': status},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['num_pendents'], pending)
            reservation.refresh_from_db()
            self.assertEqual(reservation.estat, status)

        extra.refresh_from_db()
        self.assertEqual(extra.titol, 'Avís')


class ApplyTemplateReplacementTests(TestCase):
    def setUp(self):
        self.technician = User.objects.create_user(
            username='tecnic', password='test-password', is_staff=True
        )
        self.entity = User.objects.create_user(username='clubcorbera', password='test-password')
        self.space = Instalacio.objects.create(nom='Pavelló')
        self.template = PlantillaReserva.objects.create(
            instalacio=self.space,
            dia_setmana=0,
            inici=time(8, 0),
            final=time(9, 0),
            activitat='Entrenament nou',
            user=self.entity,
        )
        self.start = timezone.make_aware(datetime(2030, 4, 1, 8, 0))
        self.old_template_reservation = Reserva.objects.create(
            entitat=self.entity,
            instalacio=self.space,
            activitat='CLUBCORBERA: Entrenament antic',
            inici=self.start,
            final=self.start + timedelta(hours=1),
            estat='validada',
            origen_plantilla=True,
        )
        self.manual_reservation = Reserva.objects.create(
            entitat=self.entity,
            instalacio=self.space,
            activitat='CLUBCORBERA: Reserva manual',
            inici=timezone.make_aware(datetime(2030, 4, 1, 10, 0)),
            final=timezone.make_aware(datetime(2030, 4, 1, 11, 0)),
            estat='validada',
            origen_plantilla=False,
        )
        outside_start = timezone.make_aware(datetime(2030, 4, 8, 8, 0))
        self.outside_reservation = Reserva.objects.create(
            entitat=self.entity,
            instalacio=self.space,
            activitat='CLUBCORBERA: Plantilla fora del període',
            inici=outside_start,
            final=outside_start + timedelta(hours=1),
            estat='validada',
            origen_plantilla=True,
        )

    def test_replaces_only_marked_template_reservations_in_selected_period(self):
        self.client.force_login(self.technician)
        response = self.client.post(
            reverse('aplicar_plantilla'),
            {'data_inici': '2030-04-01', 'data_fi': '2030-04-01'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Reserva.objects.filter(pk=self.old_template_reservation.pk).exists())
        self.assertTrue(Reserva.objects.filter(pk=self.manual_reservation.pk).exists())
        self.assertTrue(Reserva.objects.filter(pk=self.outside_reservation.pk).exists())
        replacement = Reserva.objects.get(inici=self.start, origen_plantilla=True)
        self.assertEqual(replacement.activitat, 'CLUBCORBERA: Entrenament nou')

    def test_date_selection_applies_matching_weekdays_only(self):
        for weekday, activity in [(2, 'Dimecres'), (3, 'Dijous')]:
            PlantillaReserva.objects.create(
                instalacio=self.space, dia_setmana=weekday, inici=time(8), final=time(9),
                activitat=activity, user=self.entity,
            )
        self.client.force_login(self.technician)
        endpoint = reverse('aplicar_plantilla')
        cases = [
            ('dia', '2030-04-03', '2030-04-04', {3}),
            ('periode', '2030-04-03', '2030-04-04', {3, 4}),
            ('setmana', '2030-04-03', '', {1, 3, 4}),
        ]
        for mode, start, end, expected in cases:
            with self.subTest(mode=mode):
                response = self.client.post(endpoint, {
                    'mode': mode, 'data_inici': start, 'data_fi': end,
                })
                self.assertEqual(response.url, f"{reverse('inici')}?data={start}")
                marked = Reserva.objects.filter(origen_plantilla=True).exclude(
                    pk=self.outside_reservation.pk
                )
                expected_days = expected | {1}
                self.assertEqual(
                    sorted(timezone.localtime(r.inici).day for r in marked), sorted(expected_days)
                )
                self.assertTrue(Reserva.objects.filter(pk=self.manual_reservation.pk).exists())
                self.assertEqual(
                    Reserva.objects.filter(pk=self.old_template_reservation.pk).exists(),
                    mode != 'setmana',
                )

    def test_manual_reservation_in_child_space_blocks_new_template_without_being_changed(self):
        child = Instalacio.objects.create(nom='Pavelló pista 1', parent=self.space)
        manual_child = Reserva.objects.create(
            entitat=self.entity,
            instalacio=child,
            activitat='CLUBCORBERA: Manual al subespai',
            inici=self.start,
            final=self.start + timedelta(hours=1),
            estat='validada',
            origen_plantilla=False,
        )
        self.client.force_login(self.technician)
        response = self.client.post(
            reverse('aplicar_plantilla'),
            {'data_inici': '2030-04-01', 'data_fi': '2030-04-01'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Reserva.objects.filter(pk=manual_child.pk).exists())
        self.assertFalse(Reserva.objects.filter(
            instalacio=self.space, inici=self.start, origen_plantilla=True
        ).exists())

    def test_template_apply_is_post_only_and_does_not_change_rows_on_get(self):
        self.client.force_login(self.technician)
        response = self.client.get(
            reverse('aplicar_plantilla'),
            {'data_inici': '2030-04-01', 'data_fi': '2030-04-01'},
        )
        self.assertEqual(response.status_code, 405)
        self.assertTrue(Reserva.objects.filter(pk=self.old_template_reservation.pk).exists())


class ConciergeDayTests(TestCase):
    def setUp(self):
        self.technician = User.objects.create_user(username='tecnic', is_staff=True)
        self.concierge = User.objects.create_user(username='conserge', is_staff=True)
        self.concierge.groups.add(Group.objects.create(name='Conserge'))
        self.horari = HorariConserge.objects.create(
            conserge=self.concierge, torn='A', data_inici='2030-04-01'
        )
        self.url = reverse('modificar_dia_consergeria', args=[self.horari.pk])
        self.client.force_login(self.technician)

    def calendar(self):
        response = self.client.get(reverse('api_horaris_consergeria'), {
            'start': '2030-04-01T00:00:00+02:00',
            'end': '2030-05-01T00:00:00+02:00',
        })
        return {item['data']: item for item in response.json()}

    def test_edit_and_remove_affect_only_the_selected_date(self):
        before = self.calendar()
        response = self.client.post(self.url, {
            'data': '2030-04-01', 'accio': 'desar', 'inici': '15:00', 'final': '24:00',
        })
        self.assertEqual(response.status_code, 200)
        expected = before | {'2030-04-01': before['2030-04-01'] | {'inici': '15:00', 'final': '24:00'}}

        self.client.force_login(self.concierge)
        self.assertEqual(self.calendar(), expected)

        self.client.force_login(self.technician)
        response = self.client.post(self.url, {'data': '2030-04-01', 'accio': 'eliminar'})
        self.assertEqual(response.status_code, 200)
        del expected['2030-04-01']
        self.assertEqual(self.calendar(), expected)
        self.horari.refresh_from_db()
        self.assertEqual(self.horari.torn, 'A')

    def test_concierge_cannot_change_own_schedule(self):
        self.client.force_login(self.concierge)
        response = self.client.post(self.url, {'data': '2030-04-01', 'accio': 'eliminar'})
        self.assertEqual(response.status_code, 403)

    def test_invalid_hours_and_unscheduled_day_are_rejected(self):
        response = self.client.post(self.url, {
            'data': '2030-04-01', 'accio': 'desar', 'inici': '24:00', 'final': '14:30',
        })
        self.assertEqual(response.status_code, 400)
        response = self.client.post(self.url, {'data': '2030-04-03', 'accio': 'eliminar'})
        self.assertEqual(response.status_code, 404)
