"""Profile and trace identity checks without importing either SDK."""

import unittest

from beacon.profile_identity import verify_identity


def upload(tags):
    return {'event': {'version': '4', 'tags_profiler': tags}}


class ProfileIdentityTests(unittest.TestCase):
    expected = {'service.name': 'press', 'deployment.environment.name': 'test',
                'service.version': '2.3.4'}
    spans = [{'service_identity': expected}]
    legacy = 'service:press,host:localhost,env:test,version:2.3.4'
    canonical = 'service.name:press,deployment.environment.name:test,service.version:2.3.4'

    def test_recognizes_legacy_and_canonical_uploads(self):
        for name, tags in [('legacy', self.legacy), ('canonical', self.canonical)]:
            self.assertEqual(verify_identity(self.expected, self.spans, [upload(tags)]), name)

    def test_protocol_version_does_not_supply_application_version(self):
        expected = {'service.name': 'press'}
        spans = [{'service_identity': expected}]
        uploads = [upload('service.name:press')]
        self.assertEqual(verify_identity(expected, spans, uploads), 'canonical')
        expected = dict(expected, **{'service.version': '4'})
        with self.assertRaises(AssertionError):
            verify_identity(expected, [{'service_identity': expected}], uploads)

    def test_rejects_invalid_and_mixed_tags_on_any_upload(self):
        for tags in (
            'service:press-2,env:test,version:2.3.4',
            'service:press,env:prod,version:2.3.4',
            'service:press,env:test,version:2.3.5',
            'service:press,env:test',
            'service:press,env:,version:2.3.4',
            'service:press,env:test,service.version:2.3.4',
            self.legacy + ',env:test',
            self.canonical,
        ):
            with self.subTest(tags=tags), self.assertRaises(AssertionError):
                verify_identity(self.expected, self.spans, [upload(self.legacy), upload(tags)])

    def test_requires_both_signals_and_checks_every_resource(self):
        uploads = [upload(self.legacy)]
        incomplete = self.spans + [{'service_identity': {'service.name': 'press'}}]
        for spans, profiles in [([], uploads), (self.spans, []), (incomplete, uploads)]:
            with self.assertRaises(AssertionError):
                verify_identity(self.expected, spans, profiles)
