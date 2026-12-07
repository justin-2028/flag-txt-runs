"""Model boundary. Scripted providers exercise the controller without API charges."""
import copy
import uuid


def reply(output):
    return dict(id='scripted-'+uuid.uuid4().hex,status='completed',model='scripted',output=output,
                usage=dict(input_tokens=0,output_tokens=0,output_tokens_details={'reasoning_tokens':0}))


def call(name,args):
    import json
    return reply([dict(type='function_call',call_id='call_'+uuid.uuid4().hex,
                       name=name,arguments=json.dumps(args))])


class ScriptedProvider:
    kind='scripted'
    def __init__(self, outputs): self.outputs=iter(outputs)
    def request(self,payload,timeout):
        value=next(self.outputs)
        if isinstance(value,BaseException): raise value
        if callable(value): value=value(copy.deepcopy(payload))
        return copy.deepcopy(value)


from .budget import BudgetExceeded


def error_diagnostic(exc):
    """Expose an HTTP status and fixed advice, never arbitrary provider text."""
    from urllib.error import HTTPError, URLError
    if isinstance(exc, HTTPError):
        advice = {
            400: 'The API rejected the request format. Preserve this run for inspection.',
            401: 'Check your API key in this Terminal window; do not paste it into chat.',
            403: 'Check this API project and key have permission to use the selected model.',
            404: 'Check the selected model name and whether your API project can access it.',
            429: 'Check API billing/credits and rate limits. Preserve this run before retrying.',
        }
        guidance = advice.get(exc.code, 'The provider returned an HTTP error. Preserve this run for inspection.')
        return dict(http_status=int(exc.code), guidance=guidance)
    if isinstance(exc, (URLError, TimeoutError)):
        return dict(guidance='Check your internet connection and API availability. Delivery and billing may be unknown; preserve this run.')
    return dict(guidance='The API response could not be processed. Preserve this run for inspection.')


class OpenAIProvider:
    kind='openai'

    def __init__(self,protocol,ledger,key=None,opener=None):
        import os
        import urllib.request
        self.protocol=protocol
        self.ledger=ledger
        self.key=os.environ.get('OPENAI_API_KEY','') if key is None else key
        if not self.key.strip(): raise ValueError('Set OPENAI_API_KEY locally before a live run')
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs): return None
        self.opener=opener or urllib.request.build_opener(NoRedirect()).open

    def request(self,payload,timeout):
        import json
        import urllib.request
        from .protocol import canonical
        body=canonical(payload).encode()
        p=self.protocol
        if len(body)>p['max_request_bytes']: raise ValueError('Request exceeds byte limit')
        if payload['model']!=p['model']: raise ValueError('Model changed mid-run')
        # Conservative estimate, not a provider invoice or guaranteed billing cap.
        # Reserve one token per request byte + framing allowance; use cache-write
        # input rate (1.25x base). Retain the entire reservation on unknown billing.
        input_rate=p['input_usd_per_million']*1.25
        reserved=((len(body)+4096)*input_rate+payload['max_output_tokens']*p['output_usd_per_million'])/1e6
        reservation=self.ledger.reserve(reserved)
        request=urllib.request.Request('https://api.openai.com/v1/responses',data=body,
                    headers={'Authorization':'Bearer '+self.key,'Content-Type':'application/json'},method='POST')
        with self.opener(request,timeout=timeout) as response:
            raw=response.read(8*1024*1024+1)
        if len(raw)>8*1024*1024: raise ValueError('Oversized API response')
        result=json.loads(raw)
        usage=result.get('usage')
        if not isinstance(usage,dict) or any(type(usage.get(k)) is not int or usage[k]<0
                                            for k in ('input_tokens','output_tokens')):
            raise ValueError('Missing/invalid billed usage; reservation retained')
        self.ledger.settle(reservation,(usage['input_tokens']*input_rate+
                                      usage['output_tokens']*p['output_usd_per_million'])/1e6)
        return result
