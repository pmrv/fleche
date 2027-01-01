# Changelog

## [0.27.0](https://github.com/pmrv/fleche/compare/0.26.1...0.27.0) (2027-01-01)


### Features

* **storage:** fold values by summed size with a remaining_size on value backends ([#1098](https://github.com/pmrv/fleche/issues/1098)) ([e503f73](https://github.com/pmrv/fleche/commit/e503f737cfb7e6f0789229ec183976bb7222ec76))


### Bug Fixes

* **config:** do not report a template builder's TypeError as bad arguments ([#1169](https://github.com/pmrv/fleche/issues/1169)) ([523ac40](https://github.com/pmrv/fleche/commit/523ac4010b44d75334da56146784b5b977c78db3))
* **executor:** treat an entry evicted during submit as a miss ([#1151](https://github.com/pmrv/fleche/issues/1151)) ([18d49be](https://github.com/pmrv/fleche/commit/18d49be263572ef4e79e20b6611751b903602044))
* **metadata:** Runtime.keys omits cputime/systime without resource ([#1137](https://github.com/pmrv/fleche/issues/1137)) ([859799f](https://github.com/pmrv/fleche/commit/859799f66ab0eed07fdafc0fbca3d2db829c734e))
* **storage:** do not create the root directory when reading file storage ([#1165](https://github.com/pmrv/fleche/issues/1165)) ([613d176](https://github.com/pmrv/fleche/commit/613d1764f1924da70453fa2d361c0e453361f45a))
* **storage:** wait up to 60 s for a multi-bag lock by default ([#1162](https://github.com/pmrv/fleche/issues/1162)) ([2feeba6](https://github.com/pmrv/fleche/commit/2feeba60a0f5eb661cc00fd7afacc3a0ec98a341))

## [0.26.1](https://github.com/pmrv/fleche/compare/0.26.0...0.26.1) (2026-12-07)


### Bug Fixes

* **query:** honour hash_version/hash_module in .query() ([#1118](https://github.com/pmrv/fleche/issues/1118)) ([ec4d85d](https://github.com/pmrv/fleche/commit/ec4d85dd1fb65d2642aa6bc26497be125dbf4c9b))

## [0.26.0](https://github.com/pmrv/fleche/compare/0.25.0...0.26.0) (2026-11-19)


### Features

* **storage:** treat namedtuples as scalars (depth 0) when destructuring ([#1094](https://github.com/pmrv/fleche/issues/1094)) ([8076fba](https://github.com/pmrv/fleche/commit/8076fbab8e79252c7bcb68eb6bee2210d15f1b94))


### Bug Fixes

* **fleche-ase:** leave verbose out of thermochemistry digests ([#1102](https://github.com/pmrv/fleche/issues/1102)) ([0019268](https://github.com/pmrv/fleche/commit/00192687d1782b6c94ea701b58b88428dfca024f))
* **query:** require a key for QueryIterator.sorted() ([#1100](https://github.com/pmrv/fleche/issues/1100)) ([1d96557](https://github.com/pmrv/fleche/commit/1d96557da7becb1e170388eba32d8cac7b40823a))
* **storage:** store records with pickle hooks whole ([#1105](https://github.com/pmrv/fleche/issues/1105)) ([59aa783](https://github.com/pmrv/fleche/commit/59aa7836ab1c4a6ecb415e59e053bf43ac95216f))

## [0.25.0](https://github.com/pmrv/fleche/compare/0.24.0...0.25.0) (2026-11-18)


### Features

* **fleche-ase:** move fleche-ase into the monorepo, as src/fleche-ase ([#1075](https://github.com/pmrv/fleche/issues/1075)) ([c02c0d9](https://github.com/pmrv/fleche/commit/c02c0d9aabad03d29300318d6e7148cb6cbda1be))
* **storage:** ChildItems, a destructure entry point, and object arrays destructured by fleche-numpy ([#1074](https://github.com/pmrv/fleche/issues/1074)) ([d13095c](https://github.com/pmrv/fleche/commit/d13095c0e3e031354263c2b0b2a1c89e6e9ceb20))
* **storage:** make the pickle-family gzip level configurable ([#1071](https://github.com/pmrv/fleche/issues/1071)) ([8fccf2e](https://github.com/pmrv/fleche/commit/8fccf2ef032d6d5af4b85d9a538dbdbfb1788fde))
* **storage:** sister packages declare their types as depth-0 leaves ([#1083](https://github.com/pmrv/fleche/issues/1083)) ([644c64f](https://github.com/pmrv/fleche/commit/644c64f45e0031bf2d31ad934506a82d3395a5b3))


### Bug Fixes

* **fleche-ase:** digest ASE constraints through a hook ([#1085](https://github.com/pmrv/fleche/issues/1085)) ([03e3ce5](https://github.com/pmrv/fleche/commit/03e3ce58e7f9c0b07f480cd9acbf52eb271e44b0))
* **storage:** inline None, datetimes, np.bool_ and pd.NA when destructuring ([#1073](https://github.com/pmrv/fleche/issues/1073)) ([6624faf](https://github.com/pmrv/fleche/commit/6624faf07e0e628118cdbb7baddb71e7657b1dcc))


### Performance Improvements

* **digest:** keep the hooks in stable tuples, checked once per type ([#1064](https://github.com/pmrv/fleche/issues/1064)) ([1b63408](https://github.com/pmrv/fleche/commit/1b634086261ee5ec9ba95dfc04c511f79cc2690a))
* **storage:** import SQLAlchemy only when SQL storage is used ([#1061](https://github.com/pmrv/fleche/issues/1061)) ([dbfa83b](https://github.com/pmrv/fleche/commit/dbfa83b6c9968bdabfa2013334316de0fb6974a3))
* **storage:** skip writing values that are already stored ([#1072](https://github.com/pmrv/fleche/issues/1072)) ([bb79642](https://github.com/pmrv/fleche/commit/bb79642f6dbcc0dcff1a6d18ff71e7df2435f0f0))

## [0.24.0](https://github.com/pmrv/fleche/compare/0.23.1...0.24.0) (2026-11-16)


### ⚠ BREAKING CHANGES

* code that relied on fleche to install numpy or pandas must depend on them itself, or on fleche[numpy] / fleche[pandas].
* **digest:** digesting numpy arrays, np.bool_, np.timedelta64 or pandas objects requires fleche-numpy / fleche-pandas (the fleche[numpy] and fleche[pandas] extras). A type with both __digest__ and an entry-point hook digests by __digest__. fleche._hashing is renamed fleche.hashing.

### Features

* **digest:** move numpy and pandas digests into sister packages ([#1058](https://github.com/pmrv/fleche/issues/1058)) ([4aaebce](https://github.com/pmrv/fleche/commit/4aaebcedfd19d398a082427d88bc135b423314e5))
* drop numpy and pandas from fleche's dependencies ([#1060](https://github.com/pmrv/fleche/issues/1060)) ([db48536](https://github.com/pmrv/fleche/commit/db48536623bdf971b953d0bded1dbc85dc4226b3))
* **query:** import pandas only when table() is called ([#1059](https://github.com/pmrv/fleche/issues/1059)) ([52e8fab](https://github.com/pmrv/fleche/commit/52e8fabdef27eedd0d51364d65525530f0109e5f))

## [0.23.1](https://github.com/pmrv/fleche/compare/0.23.0...0.23.1) (2026-11-15)


### Bug Fixes

* **benchmarks:** don't measure hit-phase timing against evicted keys ([#804](https://github.com/pmrv/fleche/issues/804)) ([3d9c242](https://github.com/pmrv/fleche/commit/3d9c242920dac7b729ba04f8b02ab6b863b65902))
* **sql:** survive concurrent processes on a shared server database ([#1054](https://github.com/pmrv/fleche/issues/1054)) ([8f33053](https://github.com/pmrv/fleche/commit/8f330533a8d327b7a37ee7993ff830374d80b4af))
* **state:** serialise BoundWrapper.func by value when not importable by reference ([#887](https://github.com/pmrv/fleche/issues/887)) ([ea20aff](https://github.com/pmrv/fleche/commit/ea20aff8c5a0cb35f82bff7d5b2136c00af2fe8b))

## [0.23.0](https://github.com/pmrv/fleche/compare/0.22.4...0.23.0) (2026-11-14)


### Features

* **digest:** digest timedeltas by exact duration ([#1023](https://github.com/pmrv/fleche/issues/1023)) ([a2b9b88](https://github.com/pmrv/fleche/commit/a2b9b888d06a94fbb58596c260d3b9c61024a99c))


### Bug Fixes

* **storage:** report an unserialisable value as SaveError, not the serializer's exception ([#1049](https://github.com/pmrv/fleche/issues/1049)) ([a97d4dc](https://github.com/pmrv/fleche/commit/a97d4dc897ed1e1bf9705f589c0b81e1ef37ad46))

## [0.22.4](https://github.com/pmrv/fleche/compare/0.22.3...0.22.4) (2026-11-06)


### Bug Fixes

* **call:** keep an explicit __version__ when the module cannot be imported ([#1028](https://github.com/pmrv/fleche/issues/1028)) ([f47005c](https://github.com/pmrv/fleche/commit/f47005c572d6c5eed65f6a28fab96b58bebef815))

## [0.22.3](https://github.com/pmrv/fleche/compare/0.22.2...0.22.3) (2026-11-06)


### Bug Fixes

* **digest:** digest numbers by exact value through a downcast tree ([#1020](https://github.com/pmrv/fleche/issues/1020)) ([4daccb3](https://github.com/pmrv/fleche/commit/4daccb3f34bf9f6b87620105a1f7e8bfde11155f))

## [0.22.2](https://github.com/pmrv/fleche/compare/0.22.1...0.22.2) (2026-10-23)


### Bug Fixes

* **digest:** digest object and structured numpy arrays by value ([#1010](https://github.com/pmrv/fleche/issues/1010)) ([35fae96](https://github.com/pmrv/fleche/commit/35fae964b3b1c7bc7ff2301fd830baad6c360538))
* **digest:** hash pandas object columns pandas cannot hash faithfully ([#1006](https://github.com/pmrv/fleche/issues/1006)) ([c0eed1b](https://github.com/pmrv/fleche/commit/c0eed1bd75c1f5ff0c19d8ddb13baa1158653a13))

## [0.22.1](https://github.com/pmrv/fleche/compare/0.22.0...0.22.1) (2026-09-03)


### Bug Fixes

* **digest:** fold captured variables and argument defaults into function digests ([#909](https://github.com/pmrv/fleche/issues/909)) ([cb9ed6c](https://github.com/pmrv/fleche/commit/cb9ed6c3e7c0f1a246b007cd023a28b8b72a52a9))

## [0.22.0](https://github.com/pmrv/fleche/compare/0.21.2...0.22.0) (2026-08-28)


### ⚠ BREAKING CHANGES

* **storage:** ValuePickleFile/CallPickleFile (and other FileStorage subclasses that don't lock) no longer accept lock_timeout in their constructors; only config dicts retain backwards compatibility.
* **caches:** calls of argument-mutating functions are recorded under the pre-call argument state; caches populated under the old keying re-execute once and re-record correctly.

### Features

* **caches:** seal call identity before the function body runs ([#793](https://github.com/pmrv/fleche/issues/793)) ([8d7dc91](https://github.com/pmrv/fleche/commit/8d7dc91a8e35fda6de6531e394b0f8c921846a4e))
* **metadata:** add cputime/systime to Runtime metadata ([#851](https://github.com/pmrv/fleche/issues/851)) ([51d487f](https://github.com/pmrv/fleche/commit/51d487faac840f6bbce2eee9dde4e87f762dd006))
* **storage:** atomic renames instead of file locks in pickle-family backends ([f9475e2](https://github.com/pmrv/fleche/commit/f9475e20d9a1965ed05c592f69cee98c5790844b))
* **storage:** atomic renames instead of file locks in pickle-family backends ([#843](https://github.com/pmrv/fleche/issues/843)) ([efde8ac](https://github.com/pmrv/fleche/commit/efde8ac13dfc986e01b63920c5803bbcb6ec8685))


### Bug Fixes

* **digest:** correct duplicate entry-point-hook log in load_entry_points ([#864](https://github.com/pmrv/fleche/issues/864)) ([cc07be9](https://github.com/pmrv/fleche/commit/cc07be95f5361bca3f9a52883e687921c389eb40))
* **notebooks:** pin a fork context for the process-pool examples ([6e40105](https://github.com/pmrv/fleche/commit/6e401058f3ced5912f16d9420049be16e6776464))


### Miscellaneous Chores

* release 2.0.0 ([43b33b1](https://github.com/pmrv/fleche/commit/43b33b1b54cc0e2d8dd305a70ae7c815c80046ac))


### Code Refactoring

* **storage:** drop lock_timeout from the lock-free file backends ([3db9f75](https://github.com/pmrv/fleche/commit/3db9f75309964b2cbfbdb3cb8e47ddb3d46ae345))

## [0.21.2](https://github.com/pmrv/fleche/compare/0.21.1...0.21.2) (2026-08-06)


### Bug Fixes

* **sql:** use last-wins tie-break for duplicate /proc/mounts entries ([#822](https://github.com/pmrv/fleche/issues/822)) ([a45fb96](https://github.com/pmrv/fleche/commit/a45fb9682f8c904a529eff25da8faa400a40c1f8))

## [0.21.1](https://github.com/pmrv/fleche/compare/0.21.0...0.21.1) (2026-08-05)


### Bug Fixes

* **config:** resolve relative fleche.toml paths against the file's own directory ([#816](https://github.com/pmrv/fleche/issues/816)) ([fbf5480](https://github.com/pmrv/fleche/commit/fbf5480a004cea39bf63ad4dac6cdfa7b5c3f52b))
* **sql:** disable WAL journal mode on network filesystems ([#820](https://github.com/pmrv/fleche/issues/820)) ([131eecf](https://github.com/pmrv/fleche/commit/131eecf8c3e64b1d8d3ad2faf4fc6073fc67a71a))

## [0.21.0](https://github.com/pmrv/fleche/compare/0.20.0...0.21.0) (2026-07-21)


### Features

* **config:** add cache templates and BaseCache.from_config ([#777](https://github.com/pmrv/fleche/issues/777)) ([bc43482](https://github.com/pmrv/fleche/commit/bc43482d16216643efb30e5f515531f43e3426ea)), closes [#732](https://github.com/pmrv/fleche/issues/732)


### Bug Fixes

* **wrapper:** make the cached wrapper cloudpicklable by value ([#778](https://github.com/pmrv/fleche/issues/778)) ([e240a3a](https://github.com/pmrv/fleche/commit/e240a3ae71292249f0eb2fec8f161e2b1f1996cb))

## [0.20.0](https://github.com/pmrv/fleche/compare/0.19.2...0.20.0) (2026-07-17)


### Features

* **storage:** default prefix_length=2 and remaining_depth=1 ([#749](https://github.com/pmrv/fleche/issues/749)) ([7be2504](https://github.com/pmrv/fleche/commit/7be25041a6088e1002bd3c10d7c29a4b95be514b))
* **storage:** refix() re-sharding and prefix-length layout validation for HDF5 backend ([#748](https://github.com/pmrv/fleche/issues/748)) ([efb1c84](https://github.com/pmrv/fleche/commit/efb1c84d66ad05faaaa6ca6224eb66e4cb6e64ec))
* **storage:** support fixed prefix-length multi-bagging for HDF5 backend ([#746](https://github.com/pmrv/fleche/issues/746)) ([7eb272a](https://github.com/pmrv/fleche/commit/7eb272a5590940aaf84d3ed28eba2a50f434c64a))

## [0.19.2](https://github.com/pmrv/fleche/compare/0.19.1...0.19.2) (2026-07-06)


### Bug Fixes

* don't double-bind an already-bound BoundWrapper in wrap_executor.submit ([#724](https://github.com/pmrv/fleche/issues/724)) ([21f7ce3](https://github.com/pmrv/fleche/commit/21f7ce332d04729c96f5690bcd5ed7faafd1a5b4))

## [0.19.1](https://github.com/pmrv/fleche/compare/0.19.0...0.19.1) (2026-07-06)


### Bug Fixes

* always bind non-fleche callables in wrap_executor.submit ([#722](https://github.com/pmrv/fleche/issues/722)) ([3a8e8c2](https://github.com/pmrv/fleche/commit/3a8e8c2f8c7964302889a31d0b287e931136b604))

## [0.19.0](https://github.com/pmrv/fleche/compare/0.18.0...0.19.0) (2026-07-06)


### Features

* **config:** add [default] root tag to stop upward config merge ([#719](https://github.com/pmrv/fleche/issues/719)) ([7cd34df](https://github.com/pmrv/fleche/commit/7cd34df4e9cdfc46f7561eb03cb9fa1b55a74e34))

## [0.18.0](https://github.com/pmrv/fleche/compare/0.17.0...0.18.0) (2026-07-01)


### Features

* add CachePool, a read-only collection of caches ([#689](https://github.com/pmrv/fleche/issues/689)) ([9cbcfbe](https://github.com/pmrv/fleche/commit/9cbcfbee99b76b708c394a841fececd656f39f33))
* **storage:** guard MemoryBackend subclasses against silent __hash__ loss ([#683](https://github.com/pmrv/fleche/issues/683)) ([f8ce0c8](https://github.com/pmrv/fleche/commit/f8ce0c8c9d180bfbba92e391792ab9105aebb7d7))


### Bug Fixes

* **digest:** hash pandas DataFrame/Series/Index by content ([#675](https://github.com/pmrv/fleche/issues/675)) ([0e95163](https://github.com/pmrv/fleche/commit/0e95163bb8bda1bb9f1e3df2a6d5841f0c259bde))

## [0.17.0](https://github.com/pmrv/fleche/compare/0.16.0...0.17.0) (2026-06-21)


### Features

* **cache:** BaseCache(OperationContext) + PerKeyLockMixin on Cache (steps 4-5 of [#569](https://github.com/pmrv/fleche/issues/569)) ([#622](https://github.com/pmrv/fleche/issues/622)) ([095432d](https://github.com/pmrv/fleche/commit/095432d141925204eea951f4de2173d5558d8aa1))


### Bug Fixes

* **benchmarks:** restore __hash__ on raw Memory subclasses ([#632](https://github.com/pmrv/fleche/issues/632)) ([17b681b](https://github.com/pmrv/fleche/commit/17b681b0c5bcb38471a420c65c1d5cacc20e50d0))
* **caches:** make redigest() save+evict atomic per key ([#451](https://github.com/pmrv/fleche/issues/451)) ([#631](https://github.com/pmrv/fleche/issues/631)) ([d22e882](https://github.com/pmrv/fleche/commit/d22e882365220b262a892f679def6d78480d4132))
* **caches:** serialize CacheStack.load() auto-transfer to base cache ([#629](https://github.com/pmrv/fleche/issues/629)) ([f70f72c](https://github.com/pmrv/fleche/commit/f70f72c37a799c307aee5c7c57810063088cdf2d))
* **digest:** handle type objects without raising Indigestible ([#651](https://github.com/pmrv/fleche/issues/651)) ([55a8d9a](https://github.com/pmrv/fleche/commit/55a8d9a32fbbc4ca546dcc3413949cd62699c68b))
* **query:** make transfer check-then-save atomic via target per-key lock ([#630](https://github.com/pmrv/fleche/issues/630)) ([5f0d05f](https://github.com/pmrv/fleche/commit/5f0d05f255680c1b288aaf4e675baeef5a3f17a7))
* **tests:** allow byte-distinct NaNs to digest differently ([#666](https://github.com/pmrv/fleche/issues/666)) ([973dbd0](https://github.com/pmrv/fleche/commit/973dbd0bdec327d1d3a6f9699100b1c20d9da610))
* **wrapper:** narrow _in_flight to the cache-write gap, not full computation ([#627](https://github.com/pmrv/fleche/issues/627)) ([8b0abaa](https://github.com/pmrv/fleche/commit/8b0abaa922f3135846873158e7809047f18ad2cc))


### Performance Improvements

* avoid double H5Bag file open on load ([#616](https://github.com/pmrv/fleche/issues/616)) ([8fbcae4](https://github.com/pmrv/fleche/commit/8fbcae4a5efe35285d0454a7bdd7c8a2fc3f49f8))

## [0.16.0](https://github.com/pmrv/fleche/compare/0.15.0...0.16.0) (2026-05-30)


### Features

* add LazyCall.to_digested_call() — public inverse of DigestedCall.fetch() ([#599](https://github.com/pmrv/fleche/issues/599)) ([a4e06f8](https://github.com/pmrv/fleche/commit/a4e06f8fbf88d44b84aaf5586b6b7a3efdbdb34c))
* **storage:** add `intent` parameter to `_operation_context` (step 1 of [#569](https://github.com/pmrv/fleche/issues/569)) ([#601](https://github.com/pmrv/fleche/issues/601)) ([6562c7f](https://github.com/pmrv/fleche/commit/6562c7f9cc8ba9efa4198ac52af4aeea5fcf4672))

## [0.15.0](https://github.com/pmrv/fleche/compare/0.14.0...0.15.0) (2026-05-28)


### Features

* **config:** make 'default' a special name resolving to the configured default cache ([#590](https://github.com/pmrv/fleche/issues/590)) ([d6aa58f](https://github.com/pmrv/fleche/commit/d6aa58fe97cb1cd4ebc650518fbf74cde8c88c0c))
* **remote:** add workdir option to SshCache ([b66f976](https://github.com/pmrv/fleche/commit/b66f9764d2855fadc582cae3b42447570ecc00ee))
* **remote:** SshCache for sharing fleche caches across machines ([8c6ef49](https://github.com/pmrv/fleche/commit/8c6ef49c9b9c86cec4ffeed08d789bc527afb1f2))


### Bug Fixes

* **config:** intern the default cache under None so it is reused ([a3a6c74](https://github.com/pmrv/fleche/commit/a3a6c74356bf6b3658b866c25879210e8f5ad824))
* **types:** resolve latent ty 0.0.40 errors surfaced by this branch ([9261951](https://github.com/pmrv/fleche/commit/926195124a7db1c7b8b59df0a34bd404591ac482))

## [0.14.0](https://github.com/pmrv/fleche/compare/0.13.1...0.14.0) (2026-05-27)


### Features

* **config:** walk CWD→HOME and merge fleche.toml files ([#553](https://github.com/pmrv/fleche/issues/553)) ([c3f3d20](https://github.com/pmrv/fleche/commit/c3f3d2014ad3c78e4af5503f8ad35e4fb8eeb99a))
* **metadata:** add Environment and Git metadata ([#565](https://github.com/pmrv/fleche/issues/565)) ([c671895](https://github.com/pmrv/fleche/commit/c67189557293558d9f29dcdcaae926f88e3dbcf0))
* **metadata:** add Version metadata capturing fleche version ([a813391](https://github.com/pmrv/fleche/commit/a813391c242eab32c68c9dc7c91c1696de0675a7))
* **metadata:** also record python_version in Environment ([e44a759](https://github.com/pmrv/fleche/commit/e44a7599a78b4cf74ce900103b35b775a03d6322))
* **query:** add QueryIterator.transfer for replaying matches into a target cache ([#566](https://github.com/pmrv/fleche/issues/566)) ([b3d60dc](https://github.com/pmrv/fleche/commit/b3d60dcb57422b212c455c060286791748a0ff24))
* **query:** shrink lookup keys in QueryIterator.table by default ([ce44ebb](https://github.com/pmrv/fleche/commit/ce44ebb76866bef8389bbfe40c93add44d777d25))


### Bug Fixes

* **call:** fall back to permissive signature for un-introspectable builtins ([#559](https://github.com/pmrv/fleche/issues/559)) ([d7bd30d](https://github.com/pmrv/fleche/commit/d7bd30d336080feacdc9355348bd27488c3f0149))
* **config:** default XDG_CONFIG_HOME to ~/.config per spec ([56fb9a9](https://github.com/pmrv/fleche/commit/56fb9a99f424bd79ff0a49e9723fc4e9b013a14d))
* rename put() parameter call→value to match parent class signature ([#546](https://github.com/pmrv/fleche/issues/546)) ([1f8b822](https://github.com/pmrv/fleche/commit/1f8b82288ff8234502c77edd61df0023b0663525))
* **sql:** handle legacy INTEGER version column on load ([#578](https://github.com/pmrv/fleche/issues/578)) ([1040f0d](https://github.com/pmrv/fleche/commit/1040f0d7cdc188de0af161cd18bcc2d2930bf15e))
* **types:** satisfy ty after variadic shrink ([fe7245a](https://github.com/pmrv/fleche/commit/fe7245a35674f81f983bc28a15586ce580c399a9))


### Performance Improvements

* **caches:** batch shrink via shrink(*keys) variadic API ([c9e64c4](https://github.com/pmrv/fleche/commit/c9e64c4aea00a54c9e86752ba3a291784dda5786))
* **sql:** replace ORM-materialised _evict with bulk DELETE ([#535](https://github.com/pmrv/fleche/issues/535)) ([e0eca8f](https://github.com/pmrv/fleche/commit/e0eca8f3e83a37a4dfeddb588605c8a84fc0f61b))
