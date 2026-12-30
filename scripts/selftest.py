"""Run locally with python -B scripts/selftest.py. All examples are fictional."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

sys.dont_write_bytecode = True
from audit_epro import inspect, read, on_segment, trace_features
from compare_nets import normalise, compare, nc_flags


def snapshot(file, nc=True, detached=False):
    records = []
    def emit(kind, key, obj):
        a = json.dumps(dict(type=kind,id=key))
        records.append(a+'||'+('' if obj is None else json.dumps(obj))+'|')
    def attr(key, owner, prop, value, **other):
        emit('ATTR',key,dict(parentId=owner,key=prop,value=value,**other))
    emit('DOCHEAD','s',dict(docType='SYMBOL',uuid='two'))
    for n,x in [('1',-5),('2',5)]:
        emit('PIN','p'+n,dict(x=x,y=0,partId='part'))
        attr('num'+n,'p'+n,'Pin Number',n)
    emit('DOCHEAD','h',dict(docType='SCH_PAGE',uuid='page'))
    emit('META','META',dict(title='Sample'))
    emit('COMPONENT','r',dict(x=0,y=0,rotation=90,partId='part'))
    attr('a','r','Designator','R9')
    attr('b','r','Symbol','two')
    if nc:
        attr('c','r-p2','NO_CONNECT','yes')
    for k,y in [('a',-5),('b',5)]:
        emit('WIRE',k,dict(dots=[[0,y,12,y]]))
        attr('label'+k,k,'NET','SIG'+k,valueVisible=True,x=6,y=y+int(detached))
    emit('TEXT','tx',dict(value='Control',x=8,y=15,fontSize=12))
    emit('TEXT','old',dict(value='Old note'))
    emit('TEXT','old',None)
    emit('DOCHEAD','z',dict(docType='SCH_PAGE',uuid='retired'))
    emit('DELETE_DOC','DELETE_DOC',dict(isDelete=True))
    with ZipFile(file,'w') as z:
        z.writestr('sample.epru','\n'.join(records))


class Checks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.f = Path(temp.name)/'test.epro2'
        self.base = {('A1','01'):('IN',False), ('A2','1'):('IN',False),
                     ('A2','2'):('OUT',False), ('A3','3'):('OUT',False)}
        self.spare = ('A1','02')

    def test_snapshot(self):
        snapshot(self.f, nc=False)
        docs = read(self.f)
        self.assertNotIn('retired',docs)
        r = inspect(docs, docs['page'][1], {'Control'}, [(9,-8,14,-4)])
        self.assertEqual(r['free_text'],1)
        self.assertEqual(r['review']['labels_only_candidates'],['R9'])
        self.assertEqual(len(r['review']['reserved_wires']),1)
        self.assertNotIn('check_label_origin',r['review'])
        self.assertNotIn('non_title_text',r['review'])

    def test_detached_and_note(self):
        snapshot(self.f, nc=False, detached=True)
        docs = read(self.f)
        hints = inspect(docs, docs['page'][1], set())['review']
        self.assertEqual(len(hints['check_label_origin']),2)
        self.assertEqual(len(hints['non_title_text']),1)
        self.assertFalse(on_segment((0,1),((0,0),(0,0))))

    def test_t_branch(self):
        lines = [((0,0),(5,0)), ((5,0),(10,0)), ((5,0),(5,10))]
        self.assertEqual(trace_features(lines)[0],[])
        self.assertEqual(trace_features(lines[1:])[0],[(5,0)])

    def test_same_names_wrong_members(self):
        other = dict(self.base)
        other[('A2','1')], other[('A2','2')] = other[('A2','2')], other[('A2','1')]
        code, report = compare(self.base,other)
        self.assertEqual(code,1)
        self.assertEqual(len(report['changed_peer_sets']),4)

    def test_auto_names(self):
        first = {p:('$3N12',False) for p in self.base}
        later = {p:('$3N88',False) for p in self.base}
        self.assertEqual(compare(first,later)[0],1)
        self.assertEqual(compare(first,later,allow_auto=True)[0],0)
        later[('A1','01')] = ('$3N99',False)
        self.assertEqual(compare(first,later,allow_auto=True)[0],1)

    def test_no_assumed_nc(self):
        a = dict(self.base)
        a[self.spare] = ('',None)
        b = dict(a)
        b[self.spare] = ('',True)
        self.assertEqual(compare(a,b)[0],3)
        self.assertEqual(compare(b,a)[0],3)
        self.assertEqual(compare(b,b)[0],0)
        a[self.spare] = ('',False)
        self.assertEqual(compare(a,b)[0],1)
        self.assertEqual(compare(b,a)[0],1)

    def test_added_native_nc(self):
        snapshot(self.f, nc=False)
        old = nc_flags(self.f,None)
        snapshot(self.f, nc=True)
        new = nc_flags(self.f,None)
        pins = {('R9','1'):('IN',None), ('R9','2'):('',None)}
        self.assertEqual(compare(pins,pins,new,expected_markers=old)[0],1)
        self.assertEqual(compare(pins,pins,new,expected_markers=new)[0],0)

    def test_duplicate_json(self):
        self.f.write_text('{"pins":[],"pins":[]}',encoding='utf8')
        with self.assertRaises(ValueError):
            normalise(self.f)

    def test_input_pair(self):
        pin = dict(ref='X1',pin='01',net='OUT')
        self.f.write_text(json.dumps(dict(pins=[pin])),encoding='utf8')
        a = normalise(self.f)
        data = {'components':{'x':{'props':{'Designator':'X1'},
                                  'pinInfoMap':{'01':{'number':'01','net':'OUT'}}}}}
        self.f.write_text(json.dumps(data),encoding='utf8')
        self.assertEqual(a,normalise(self.f))
        self.assertEqual(len(compare(a,a)[1]['check_single_pin_nets']),1)
        self.f.write_text(json.dumps(dict(pins=[pin,pin])),encoding='utf8')
        with self.assertRaises(ValueError):
            normalise(self.f)


if __name__ == '__main__':
    unittest.main(verbosity=2)
