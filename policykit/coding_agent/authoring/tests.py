import copy
import os
from unittest.mock import patch

from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from integrations.slack.models import SlackCommunity, SlackUser
from policyengine.models import GeneratedPolicy
from webapi.demo import USERNAME
from webapi.models import PolicyAuthoringState

STATE = {"version": 1, "form": {"policy_type": "Message review", "fields": [], "blocks": [
    {"id": "start", "label": "A message arrives", "type": "trigger", "fields": [
        {"name": "channel", "label": "Channel", "type": "text", "value": "#general"}]}]},
    "messages": [{"role": "user", "text": "Review new messages"}], "approvals": {}}


@override_settings(POLICYKIT_LOCAL_DEMO=True, POLICYKIT_AGENT_LIVE_ENABLED=False)
class AuthoringTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_local_demo", verbosity=0)
        cls.user = SlackUser.objects.get(username=USERNAME)

    def setUp(self):
        self.client.force_login(self.user, backend="integrations.slack.auth_backends.SlackBackend")
        self.state = copy.deepcopy(STATE)
        self.payload = {"name": "Authored draft", "description": "Keep the conversation", "kind": "platform",
                        "script_code": "def setup(ctx):\n    raise RuntimeError('must not execute')", "authoring": self.state}

    def post(self, path, data):
        return self.client.post('/api/app/' + path, data, content_type='application/json')

    def test_draft_round_trip_preserves_conversation_and_review_without_execution(self):
        with patch('policyengine.script_runtime.install_script_policy') as install:
            response = self.post('policies', self.payload)
            self.assertEqual(response.status_code, 201, response.content)
            install.assert_not_called()
        policy_id = response.json()['id']
        draft = GeneratedPolicy.objects.get(pk=policy_id)
        self.assertFalse(draft.is_active)
        self.assertFalse(draft.initialized)
        self.assertEqual(response.json()['authoring'], self.state)
        self.state['messages'].append({'role': 'assistant', 'text': 'Which channel?', 'options': [{'label': '#general'}]})
        self.state['approvals']['start'] = 'review-signature'
        self.assertEqual(self.client.put(f'/api/app/policies/{policy_id}', self.payload, content_type='application/json').status_code, 200)
        self.assertEqual(self.client.get(f'/api/app/policies/{policy_id}').json()['authoring'], self.state)
        self.assertEqual(PolicyAuthoringState.objects.filter(policy_id=policy_id).count(), 1)
        legacy_payload = {k: v for k, v in self.payload.items() if k != 'authoring'}
        self.client.put(f'/api/app/policies/{policy_id}', legacy_payload, content_type='application/json')
        self.assertEqual(self.client.get(f'/api/app/policies/{policy_id}').json()['authoring'], self.state)

    def test_disabled_model_calls_never_contact_provider(self):
        with patch('requests.post') as http, patch('boto3.client') as aws:
            for path in ('chat', 'flow'):
                response = self.post('agent/authoring/' + path, {'state': self.state, 'message': 'Help me decide'})
                self.assertEqual(response.status_code, 503)
            http.assert_not_called()
            aws.assert_not_called()
        self.assertFalse(self.client.get('/api/app/agent/authoring/context').json()['live_authoring'])

    def test_chat_uses_server_community_and_user_edited_draft(self):
        reply = {'reply': 'What should happen next?', 'form': self.state['form'], 'options': [{'label': 'Review first'}]}
        with patch('coding_agent.authoring.views.call_model', return_value=reply) as model:
            response = self.post('agent/authoring/chat', {'state': self.state, 'message': 'Use moderators'})
            self.assertEqual(response.status_code, 200, response.content)
            messages, system = model.call_args.args
            self.assertIn('#general', messages[-1]['content'][0]['text'])
            self.assertIn(self.user.community.community.community_name, system)
            self.assertEqual(response.json()['options'], reply['options'])
            response = self.post('agent/authoring/chat', {'state': self.state, 'message': 'test', 'community': {'name': 'Forged'}})
            self.assertEqual(response.status_code, 400)
            self.assertEqual(model.call_count, 1)

    def test_malformed_drafts_are_rejected_atomically(self):
        for mutate in (
            lambda s: s.update(version=99),
            lambda s: s['form']['blocks'][0].update(parentId={}),
            lambda s: s['form']['blocks'][0].update(parentId='start'),
            lambda s: s['form']['blocks'][0].update(variables={}),
            lambda s: s['form']['blocks'][0]['fields'][0].update(options=[{}]),
            lambda s: s['messages'].append({'role': 'assistant', 'text': 'bad', 'options': {}}),
            lambda s: s['messages'].append({'role': 'assistant', 'text': 'x' * 250001}),
        ):
            state = copy.deepcopy(STATE)
            mutate(state)
            response = self.post('policies', {**self.payload, 'authoring': state})
            self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(PolicyAuthoringState.objects.exists())
        self.assertFalse(GeneratedPolicy.objects.filter(name='Authored draft').exists())

    def test_invalid_model_output_does_not_return_a_broken_ui_document(self):
        for reply in ({'reply': 'Hello', 'options': {}}, {'reply': 'Hello', 'form': {'blocks': [{'id': 'x', 'type': 'trigger', 'parentId': 'x'}]}}):
            with patch('coding_agent.authoring.views.call_model', return_value=reply):
                self.assertEqual(self.post('agent/authoring/chat', {'state': self.state, 'message': 'test'}).status_code, 503)

    def test_auth_csrf_community_scope_and_installed_policy_are_preserved(self):
        draft = self.post('policies', self.payload).json()
        other = SlackCommunity.objects.create(team_id='AUTHORING-OTHER', community_name='Other')
        foreign = GeneratedPolicy.objects.create(community=other.community, name='Private', kind='platform', is_active=False)
        PolicyAuthoringState.objects.create(policy=foreign, data=self.state)
        self.assertEqual(self.client.get(f'/api/app/policies/{foreign.pk}').status_code, 404)
        active = GeneratedPolicy.objects.get(name='Message review')
        self.assertEqual(self.client.put(f'/api/app/policies/{active.pk}', self.payload, content_type='application/json').status_code, 400)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user, backend='integrations.slack.auth_backends.SlackBackend')
        self.assertEqual(client.post('/api/app/agent/authoring/chat', {'state': self.state, 'message': 'Hi'}, content_type='application/json').status_code, 403)
        member = SlackUser.objects.get(username='demo-alex')
        self.client.force_login(member, backend='integrations.slack.auth_backends.SlackBackend')
        self.assertEqual(self.client.get(f'/api/app/policies/{draft["id"]}').status_code, 200)
        self.assertEqual(self.post('agent/authoring/chat', {'state': self.state, 'message': 'Hi'}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get('/api/app/agent/authoring/context').status_code, 403)

    @override_settings(POLICYKIT_AGENT_LIVE_ENABLED=True)
    @patch.dict(os.environ, {'POLICYKIT_AUTHORING_MODEL': 'test-model', 'AWS_BEARER_TOKEN_BEDROCK': 'test-only'})
    def test_model_credentials_go_only_to_bedrock_and_errors_are_redacted(self):
        from .views import call_model, AssistantUnavailable
        with patch('requests.post') as http:
            http.return_value.json.return_value = {'output': {'message': {'content': [{'text': '```json\n{"reply":"Hello"}\n```'}]}}}
            self.assertEqual(call_model([], 'System'), {'reply': 'Hello'})
            self.assertTrue(http.call_args.args[0].startswith('https://bedrock-runtime.'))
            self.assertEqual(http.call_args.kwargs['headers']['Authorization'], 'Bearer test-only')
            http.side_effect = RuntimeError('private-provider-error')
            with self.assertRaises(AssistantUnavailable) as error:
                call_model([], 'System')
            self.assertNotIn('private-provider-error', str(error.exception))

    def test_original_ui_state_and_annotations_round_trip(self):
        self.state['original'] = {'level': 2, 'policyView': 'flow', 'stepId': 'start',
            'messageEdits': {'start': 'A message arrived.'}, 'acceptedDrafts': ['start'],
            'userTouchedFields': ['start.channel'], 'pendingFieldChanges': {},
            'annotations': {'category': 'Moderation / enforcement', 'specificity': '', 'notes': 'Manual review'},
            'community_context': {'description': 'A cycling club', 'channels': ['general'], 'member_count': 30}}
        result = self.post('policies', self.payload)
        self.assertEqual(result.status_code, 201, result.content)
        saved = self.client.get(f'/api/app/policies/{result.json()["id"]}').json()['authoring']
        self.assertEqual(saved, self.state)
        self.state['original']['community_context']['name'] = 'Forged community'
        self.assertEqual(self.post('policies', self.payload).status_code, 400)

    def test_field_resolution_falls_back_without_losing_typed_value(self):
        payload = {'state': self.state, 'block_id': 'start', 'field_name': 'channel', 'input_text': '#help'}
        with patch('requests.post') as provider:
            result = self.post('agent/authoring/resolve-field', payload)
            self.assertEqual(result.status_code, 200, result.content)
            self.assertEqual(result.json()['field']['value'], '#help')
            provider.assert_not_called()
        with patch('coding_agent.authoring.views.call_model', return_value={'outcome': 'snap', 'field': {'name': 'model-renamed', 'type': 'text', 'value': '#help'}}):
            result = self.post('agent/authoring/resolve-field', payload)
            self.assertEqual(result.json()['field']['name'], 'channel')
        self.assertEqual(self.post('agent/authoring/resolve-field', {**payload, 'block_id': 'foreign'}).status_code, 400)

    def test_original_flow_details_are_validated_and_preserved(self):
        flow = {'purpose': 'Review', 'lanes': ['Members', 'Moderators'], 'values': ['Participation'], 'standing': [],
                'nodes': [{'id': 'one', 'type': 'trigger', 'label': 'Message arrives', 'source_blocks': ['start'],
                           'bindings': ['start.channel', 'missing.field'], 'dials': {}, 'message': 'Thanks.'}],
                'edges': [['one', 'end', {'when': 'Done', 'default': True, 'carries': ['message']}], ['missing', 'end']]}
        with patch('coding_agent.authoring.views.call_model', return_value=flow):
            result = self.post('agent/authoring/flow', {'state': self.state})
            self.assertEqual(result.status_code, 200, result.content)
            self.assertEqual(result.json()['flow']['nodes'][0]['bindings'], ['start.channel'])
            self.assertTrue(result.json()['flow']['edges'][0][2]['default'])
            self.assertEqual(len(result.json()['flow']['edges']), 1)
        flow['nodes'][0]['dials'] = []
        flow['nodes'][0]['id'] = {}
        with patch('coding_agent.authoring.views.call_model', return_value=flow):
            self.assertEqual(self.post('agent/authoring/flow', {'state': self.state}).status_code, 503)

    def test_export_requires_resolved_fields_and_only_prepares_one_specification(self):
        from coding_agent.models import AgentRun
        payload = {'state': self.state, 'policy_name': 'Message review'}
        self.state['form']['blocks'][0]['fields'][0]['resolved'] = False
        with patch('coding_agent.authoring.views.call_model') as model:
            result = self.post('agent/authoring/generate', payload)
            self.assertFalse(result.json()['valid'])
            model.assert_not_called()
        self.state['form']['blocks'][0]['fields'][0]['resolved'] = True
        spec = {'policy_name': 'Message review', 'rules': [{'rule_name': 'Review', 'when': {'event': 'A message arrives', 'conditions': []}, 'procedure': ['Record the message'], 'exceptions': []}],
                'variables': [{'name': 'channel', 'type': 'channel', 'value': '#general', 'used_in_rules': ['Review']}], 'shared_entities': [], 'ambiguities': []}
        with patch('coding_agent.authoring.views.call_model', return_value=spec) as model:
            result = self.post('agent/authoring/generate', payload)
            self.assertEqual(result.status_code, 200, result.content)
            self.assertTrue(result.json()['valid'], result.content)
            self.assertIn('Record the message', result.json()['policy_text'])
            model.assert_called_once()
        self.assertFalse(AgentRun.objects.exists())
        self.assertFalse(GeneratedPolicy.objects.filter(name='Authored draft').exists())
