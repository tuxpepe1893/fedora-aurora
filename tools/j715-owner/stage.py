#!/usr/bin/python3
"""Prepare isolated Fedora 45 owner RPM inputs. No build, signing or installation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[2]
AURA = '2ff1f762ad6e85ffdefa594a36bfd2e7bfb36449'
PLATFORM = 'd7225e45021a83b788b3484f0551283a08cbdf23'
UBOOT = '487974e105e4c045f2bc0b966c81620621deb32e'
TREES = {
    'update-aura':'dfd4dde994a7af0fbd87bb8b8e6f7b7253ef4a81',
    'aura':'05a8053fc7ab9c8fc3e67674375166077145d05a',
    'aurora-firstboot':'a2220488e98c6f2278cec7c4f1d37a0693593644',
    'uboot-aurora':'287cd1149b6f4fb3f631ee4e348e058554fb5529',
}
# Lock the four runtime packages and owner template together, not unrelated
# packages produced by aurora-firstboot.spec.
VERSIONS = {
    'aura':'1.0.0~b23.2-8.j715owner1%{?dist}',
    'aurora-secboot':'0.1.13-32.j715owner1%{?dist}',
    'update-aura':'20261124-47.j715owner1%{?dist}.aurora',
    'uboot-aurora':'2026.07-39.j715owner1%{?dist}',
}
VERSIONS['aura-owner-stage2'] = VERSIONS['aura']


def require(ok, message):
    if not ok:
        raise ValueError(message)


def replace(text, old, new):
    require(text.count(old)==1, 'recipe drift at '+old)
    return text.replace(old,new)


def render(pkg, text):
    runtime = 'aurora-secboot' if pkg=='aurora-firstboot' else pkg
    release = VERSIONS[runtime].split('-',1)[1]
    text = replace(text, re.search(r'^Release: .+$',text,re.M)[0], 'Release: '+release)
    if pkg=='aura':
        # Keep the normal ESP and Stage 1 pins. Only the empty owner template
        # and its installed userspace tool come from the integrated checkout.
        text = replace(text,'%bcond_with gl2_ptmon',
            '%bcond_without gl2_ptmon\n%if !%{with gl2_ptmon}\n%{error:GL2 required for owner RPM}\n%endif')
        text = replace(text,'%{?owner_tarball:Source3: %{owner_tarball}}',
                       'Source3: aura-owner-'+AURA+'.tar.gz')
        text = replace(text,'%define owner_release_tag v1.0.0b23.2-7-gb87186ef',
                       '%define owner_release_tag v1.0.0b23.2-9-g'+AURA[:8])
        start=text.index('%if %{with gl2_ptmon} && %{defined owner_tarball}')
        end=text.index('# Apply the Neo fix',start)
        text=text[:start]+"""mkdir ../aura-owner
tar -xzf %{SOURCE3} --strip-components=1 -C ../aura-owner
test -f ../aura-owner/src/gl2_ptmon_select.h
""" + text[end:]
        text=replace(text,'%{?with_gl2_ptmon:GL2_PTMON=1 GL2_PTMON_DEFAULT=full}',
                     'GL2_PTMON=1 GL2_PTMON_DEFAULT=full')
    elif pkg=='aurora-firstboot':
        text=replace(text,'062c96e57e26c5f04baf181eb33baef396071a67',PLATFORM)
    elif pkg=='uboot-aurora':
        text=text.replace('ba04dbeb8d0c7633bc77780534a016253ea534ee',UBOOT)
    marker = '%description -n aurora-secboot' if pkg=='aurora-firstboot' else '\n%description\n'
    deps = ''.join('Requires: '+p+' = '+v+'\n' for p,v in VERSIONS.items() if p!=runtime)
    return replace(text,marker,deps+'\n'+marker)


def git(repo,*args):
    return ['git','--no-replace-objects','-C',str(repo),*args]


def archive(boot,repo,slug,pin,dest):
    path=dest/(slug+'-'+pin+'.tar.gz')
    prefix=repo+'-'+pin+'/'
    with path.open('xb') as stream:
        subprocess.run(git(boot/repo,'archive','--format=tar.gz','--prefix='+prefix,pin),
                       stdout=stream,check=True)
    with tarfile.open(path) as data:
        require(data.next().name==prefix.rstrip('/') and data.pax_headers['comment']==pin,
                'archive identity '+repo)


def digest(path):
    with path.open('rb') as data:
        return hashlib.file_digest(data,'sha256').hexdigest()


def stage(boot,stock,out):
    out.mkdir(mode=0o700)
    specs,src = out/'SPECS',out/'SOURCES'
    specs.mkdir()
    src.mkdir()
    for pkg,tree in TREES.items():
        path='packages/'+pkg
        actual=subprocess.check_output(git(ROOT,'rev-parse','HEAD:'+path),text=True).strip()
        require(tree==actual,'review package tree before changing '+pkg)
        for name in subprocess.check_output(git(ROOT,'ls-tree','-r','--name-only',tree),text=True).splitlines():
            raw=subprocess.check_output(git(ROOT,'cat-file','blob',tree+':'+name))
            if name==('f45/' if pkg=='uboot-aurora' else '')+pkg+'.spec':
                (specs/(pkg+'.spec')).write_text(render(pkg,raw.decode()))
            elif not name.endswith(('.spec','.md')):
                with (src/name).open('xb') as stream:
                    stream.write(raw)
    records=json.loads(subprocess.check_output(git(ROOT,'show','HEAD:sources.json')))
    pin=records['aura']
    require(pin['sha256']=='26a1a20118fabed0d92d9d873437eca982399c6fcd885be2faf43f16af542865'
            and pin['extra_sources']['aura-stage1']['sha256']=='a7323b6165518732707129550a40f2cdba53d3353c8f23012221581b7ec5c5ae'
            and pin['extra_sources']['aura-stage1-release']['sha256']=='90902aa61de9605018638f7d6c4b18e8e8f1afc72775f70621278c319962a2e4',
            'review stock inputs before changing their pins')
    for key,entry in [('aura',pin),*pin['extra_sources'].items()]:
        name=entry.get('archive_file') or key+'-'+entry['commit']+'.tar.gz'
        data=(stock/name).read_bytes()
        require(hashlib.sha256(data).hexdigest()==entry['sha256'],'stock digest '+name)
        (src/name).write_bytes(data)
    archive(boot,'aura','aura-owner',AURA,src)
    archive(boot,'aurora-platform','aurora-firstboot',PLATFORM,src)
    archive(boot,'u-boot','uboot-aurora',UBOOT,src)
    for spec in sorted(specs.glob('*.spec')):
        expanded=subprocess.check_output(['rpmspec','--define','_sourcedir '+str(src.resolve()),
            '--define','fedora 45','--define','dist .fc45','-P',spec],text=True)
        for name in re.findall(r'^(?:Source|Patch)\d+: (\S+)',expanded,re.M):
            require((src/name).is_file(),'missing '+name)
    lines=[digest(p)+'  '+str(p.relative_to(out)) for p in sorted(out.glob('*/*'))]
    (out/'SHA256SUMS').write_text('\n'.join(lines)+'\n')


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for arg in ('boot','stock','out'):
        ap.add_argument(arg,type=Path)
    args=ap.parse_args()
    os.umask(0o077)
    stage(args.boot,args.stock,args.out)
